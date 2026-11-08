#include "service_adapter.h"
#include <errno.h>

/* Example application logic: milli-degrees Celsius, 0..150 C.
 * Alarm at or above 80 C. This is synthetic input, not a hardware sensor. */
int faultlab_service_handle(uint64_t request, uint64_t *reply)
{
    if (request > UINT64_C(150000)) { return ERANGE; }
    *reply = request >= UINT64_C(80000) ? 1 : 0;
    return 0;
}
