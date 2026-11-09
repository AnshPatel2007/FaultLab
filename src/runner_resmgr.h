#ifndef FAULTLAB_RUNNER_RESMGR_H
#define FAULTLAB_RUNNER_RESMGR_H

#include <stddef.h>

/* /dev/faultlab: a QNX resource manager owned by the active runner.
 *   cat /dev/faultlab/status          live run snapshot (text)
 *   echo rearm > /dev/faultlab/control  request an explicit rearm
 *   echo abort > /dev/faultlab/control  abort the experiment
 * The paths exist only while the experiment process runs and vanish when it exits;
 * the watchdog's target lock allows one experiment at a time. */
enum fl_request { FL_REQUEST_NONE = 0, FL_REQUEST_REARM = 1, FL_REQUEST_ABORT = 2 };

/* Attach both paths and start the dispatch thread. 0 on success, -1 with errno set. */
int fl_resmgr_start(void);
/* Replace the status snapshot that readers see. */
void fl_resmgr_publish(const char *text, size_t length);
/* Take (and clear) the pending control request; abort takes precedence over rearm. */
enum fl_request fl_resmgr_take_request(void);
/* The measurement window has ended: later writes to control fail with EBUSY. */
void fl_resmgr_close_controls(void);

#endif
