#ifndef FAULTLAB_SERVICE_ADAPTER_H
#define FAULTLAB_SERVICE_ADAPTER_H

#include <stdint.h>

/* Implement this function in your adapter. The test harness owns QNX IPC,
 * scheduling, fault hooks and process lifetime. Return a QNX errno on rejection,
 * or zero after writing the reply. stdout is reserved for harness events.
 * Each test case starts a fresh process and submits one request. */
int faultlab_service_handle(uint64_t request, uint64_t *reply);

#endif
