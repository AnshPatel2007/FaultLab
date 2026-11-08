#include "service_adapter.h"
#include <errno.h>

/* Deliberately wrong comparison. Built only by the negative integration test. */
int faultlab_service_handle(uint64_t request, uint64_t *reply)
{
    if (request > UINT64_C(150000)) { return ERANGE; }
    *reply = request > UINT64_C(80000) ? 1 : 0;
    return 0;
}
