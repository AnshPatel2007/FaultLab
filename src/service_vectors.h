#ifndef FAULTLAB_SERVICE_VECTORS_H
#define FAULTLAB_SERVICE_VECTORS_H

#include <errno.h>
#include <stdint.h>
#include <string.h>

/* Native test oracle for the client only; never linked into a server implementation.
 * The table is generated at configure time from contracts/services/<id>.json by
 * cmake/faultlab_services.cmake. The host independently re-checks every recorded
 * input and reply against the same versioned JSON, so a native PASS is never trusted.
 * Contract changes require a new version, not weaker expectations under an old one. */
/* error: the QNX errno the application must reject the request with (0: it must reply). */
struct fl_service_vector { uint64_t request, reply; int error; };
struct fl_service_contract {
    const char *id;
    unsigned count;
    const struct fl_service_vector *vectors;
};
#include "faultlab_service_contracts.h"

static inline const struct fl_service_contract *fl_service_find(const char *id)
{
    for (unsigned i = 0; i < sizeof(fl_service_contracts)/sizeof(fl_service_contracts[0]); ++i) {
        if (strcmp(id, fl_service_contracts[i].id) == 0) { return &fl_service_contracts[i]; }
    }
    return NULL;
}
#endif
