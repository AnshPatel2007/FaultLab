/* /dev/faultlab resource manager: status (read) and control (write) for the active run.
 * Runs in its own dispatch thread inside faultlab_runner. The channel keeps QNX priority
 * inheritance, so each request runs at the client's priority: a `cat` from a priority-10
 * shell is served at 10 and cannot preempt the runner (20) or the conveyor (30-50).
 * Control requests only set a flag; the runner loop acts on it and records the evidence. */
#include <sys/iofunc.h>   /* before dispatch.h: makes the OCB an iofunc_ocb_t */
#include <sys/dispatch.h>

#include <errno.h>
#include <pthread.h>
#include <string.h>
#include <sys/stat.h>

#include "runner_resmgr.h"

#define FL_STATUS_MAX 1024
#define FL_CONTROL_MAX 16

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static char snapshot[FL_STATUS_MAX] = "phase preparing\n";
static size_t snapshot_length = sizeof("phase preparing\n") - 1;
static enum fl_request pending = FL_REQUEST_NONE;
static int closed;   /* set when the measurement window ends; later requests get EBUSY */

static resmgr_connect_funcs_t connect_funcs;
static resmgr_io_funcs_t status_funcs, control_funcs;
static iofunc_attr_t status_attr, control_attr;

static int status_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    const int verified = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (verified != EOK) { return verified; }
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) { return ENOSYS; }
    char copy[FL_STATUS_MAX];
    pthread_mutex_lock(&lock);
    const size_t length = snapshot_length;
    memcpy(copy, snapshot, length);
    pthread_mutex_unlock(&lock);
    /* Each open reads one consistent snapshot from its own offset. */
    const size_t offset = ocb->offset < 0 ? 0 : (size_t)ocb->offset;
    size_t count = offset < length ? length - offset : 0;
    if (count > msg->i.nbytes) { count = msg->i.nbytes; }
    ocb->offset += (off_t)count;
    _IO_SET_READ_NBYTES(ctp, (long)count);
    /* Reply from the local copy before it goes out of scope. */
    if (resmgr_msgreply(ctp, copy + offset, count) == -1) { return errno; }
    return _RESMGR_NOREPLY;
}

static int control_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    const int verified = iofunc_write_verify(ctp, msg, ocb, NULL);
    if (verified != EOK) { return verified; }
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) { return ENOSYS; }
    const size_t nbytes = (size_t)_IO_WRITE_GET_NBYTES(msg);
    if (nbytes == 0 || nbytes > FL_CONTROL_MAX) { return EINVAL; }
    char text[FL_CONTROL_MAX + 1] = {0};
    if (resmgr_msgget(ctp, text, nbytes, sizeof(msg->i)) != (ssize_t)nbytes) { return EIO; }
    size_t end = nbytes;
    while (end > 0 && (text[end - 1] == '\n' || text[end - 1] == '\r' || text[end - 1] == ' ')) { --end; }
    text[end] = '\0';
    const enum fl_request request = strcmp(text, "rearm") == 0 ? FL_REQUEST_REARM :
                                    strcmp(text, "abort") == 0 ? FL_REQUEST_ABORT : FL_REQUEST_NONE;
    if (request == FL_REQUEST_NONE) { return EINVAL; }
    pthread_mutex_lock(&lock);
    const int late = closed;
    if (!late && request > pending) { pending = request; }   /* abort outranks a pending rearm */
    pthread_mutex_unlock(&lock);
    if (late) { return EBUSY; }   /* the writer learns the request was too late, instead of silence */
    _IO_SET_WRITE_NBYTES(ctp, (long)nbytes);
    return _RESMGR_NPARTS(0);
}

static void *serve(void *context)
{
    dispatch_context_t *ctp = context;
    for (;;) {
        if ((ctp = dispatch_block(ctp)) == NULL) { break; }
        (void)dispatch_handler(ctp);
    }
    return NULL;
}

int fl_resmgr_start(void)
{
    dispatch_t *dpp = dispatch_create();
    if (dpp == NULL) { return -1; }
    resmgr_attr_t attr;
    memset(&attr, 0, sizeof(attr));
    attr.nparts_max = 1;
    attr.msg_max_size = 2048;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &status_funcs);
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &control_funcs);
    status_funcs.read = status_read;
    control_funcs.write = control_write;
    iofunc_attr_init(&status_attr, S_IFREG | 0444, NULL, NULL);
    iofunc_attr_init(&control_attr, S_IFREG | 0200, NULL, NULL);
    if (resmgr_attach(dpp, &attr, "/dev/faultlab/status", _FTYPE_ANY, 0,
                      &connect_funcs, &status_funcs, &status_attr) == -1 ||
        resmgr_attach(dpp, &attr, "/dev/faultlab/control", _FTYPE_ANY, 0,
                      &connect_funcs, &control_funcs, &control_attr) == -1) {
        return -1;
    }
    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    if (ctp == NULL) { return -1; }
    pthread_t thread;
    const int created = pthread_create(&thread, NULL, serve, ctp);
    if (created != 0) { errno = created; return -1; }
    return pthread_detach(thread) == 0 ? 0 : -1;
}

void fl_resmgr_publish(const char *text, size_t length)
{
    if (length > FL_STATUS_MAX) { length = FL_STATUS_MAX; }
    pthread_mutex_lock(&lock);
    memcpy(snapshot, text, length);
    snapshot_length = length;
    pthread_mutex_unlock(&lock);
}

void fl_resmgr_close_controls(void)
{
    pthread_mutex_lock(&lock);
    closed = 1;
    pending = FL_REQUEST_NONE;
    pthread_mutex_unlock(&lock);
}

enum fl_request fl_resmgr_take_request(void)
{
    pthread_mutex_lock(&lock);
    const enum fl_request request = pending;
    pending = FL_REQUEST_NONE;
    pthread_mutex_unlock(&lock);
    return request;
}
