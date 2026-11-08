#include "service_adapter.h"
#include <errno.h>

int faultlab_service_handle(uint64_t request, uint64_t *reply)
{
    if (request == UINT64_MAX) { return ERANGE; }
    *reply = request + 1;
    return 0;
}
