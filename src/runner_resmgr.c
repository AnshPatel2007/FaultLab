/* /dev/faultlab resource manager: status (read) and control (write) for the active run.
 * Runs in its own dispatch thread inside faultlab_runner. The channel keeps QNX priority
 * inheritance, so each request runs at the client's priority: a `cat` from a priority-10
 * shell is served at 10 and cannot preempt the runner (20) or the conveyor (30-50).
 * Control requests only set a flag; the runner loop acts on it and records the evidence. */
#include <sys/iofunc.h>   /* before dispatch.h: makes the OCB an iofunc_ocb_t */
#include <sys/dispatch.h>

#include <errno.h>
#include <pthread.h>
#include <stdlib.h>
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

/* Keep one immutable snapshot per open, including clients that read in small chunks. */
struct status_ocb {
    iofunc_ocb_t header;   /* The standard OCB must remain first. */
    size_t length;
    char text[FL_STATUS_MAX];
};

static iofunc_ocb_t *status_ocb_alloc(resmgr_context_t *ctp, iofunc_attr_t *attr)
{
    (void)ctp;
    (void)attr;
    struct status_ocb *ocb = calloc(1, sizeof(*ocb));
    if (ocb == NULL) { return NULL; }
    pthread_mutex_lock(&lock);
    ocb->length = snapshot_length;
    memcpy(ocb->text, snapshot, snapshot_length);
    pthread_mutex_unlock(&lock);
    return &ocb->header;
}

static void status_ocb_free(iofunc_ocb_t *ocb) { free(ocb); }

static iofunc_funcs_t status_ocb_funcs = {
    .nfuncs = _IOFUNC_NFUNCS, .ocb_calloc = status_ocb_alloc, .ocb_free = status_ocb_free
};
static iofunc_mount_t status_mount = {.funcs = &status_ocb_funcs};

static int status_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    const int verified = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (verified != EOK) { return verified; }
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) { return ENOSYS; }
    struct status_ocb *saved = (struct status_ocb *)ocb;
    const size_t length = saved->length;
    /* Each open reads one consistent snapshot from its own offset. */
    const size_t offset = ocb->offset < 0 ? 0 : (size_t)ocb->offset;
    size_t count = offset < length ? length - offset : 0;
    if (count > msg->i.nbytes) { count = msg->i.nbytes; }
    ocb->offset += (off_t)count;
    _IO_SET_READ_NBYTES(ctp, (long)count);
    /* A seek beyond EOF must not even form a pointer outside the saved buffer. */
    if (resmgr_msgreply(ctp, saved->text + (offset < length ? offset : length), count) == -1) { return errno; }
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
    if (memchr(text, '\0', nbytes) != NULL) { return EINVAL; }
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
    int status_id = -1, control_id = -1;
    dispatch_context_t *ctp = NULL;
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
    status_attr.mount = &status_mount;
    status_id = resmgr_attach(dpp, &attr, "/dev/faultlab/status", _FTYPE_ANY, 0,
                             &connect_funcs, &status_funcs, &status_attr);
    if (status_id == -1) { goto failed; }
    control_id = resmgr_attach(dpp, &attr, "/dev/faultlab/control", _FTYPE_ANY, 0,
                              &connect_funcs, &control_funcs, &control_attr);
    if (control_id == -1) { goto failed; }
    ctp = dispatch_context_alloc(dpp);
    if (ctp == NULL) { goto failed; }
    pthread_attr_t thread_attr;
    int created = pthread_attr_init(&thread_attr);
    if (created != 0) { errno = created; goto failed; }
    created = pthread_attr_setdetachstate(&thread_attr, PTHREAD_CREATE_DETACHED);
    pthread_t thread;
    if (created == 0) { created = pthread_create(&thread, &thread_attr, serve, ctp); }
    (void)pthread_attr_destroy(&thread_attr);
    if (created != 0) { errno = created; goto failed; }
    return 0;

failed: {
    /* Never leave a registered pathname with no dispatch thread to answer it. */
    const int saved_errno = errno;
    if (ctp != NULL) { dispatch_context_free(ctp); }
    if (control_id != -1) { (void)resmgr_detach(dpp, control_id, _RESMGR_DETACH_ALL); }
    if (status_id != -1) { (void)resmgr_detach(dpp, status_id, _RESMGR_DETACH_ALL); }
    (void)dispatch_destroy(dpp);
    errno = saved_errno;
    return -1;
}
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
