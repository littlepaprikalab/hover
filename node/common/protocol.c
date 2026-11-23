/* hover wire protocol: validation and decoding. Spec: docs/03-interfaces.md. */
#include "protocol.h"

#include <string.h>

void fo_header_init(fo_header_t *h, uint8_t type, uint8_t sender, uint32_t seq,
                    uint32_t epoch, uint64_t t_mono_ns)
{
    memset(h, 0, sizeof *h);
    h->magic[0] = FO_MAGIC_0;
    h->magic[1] = FO_MAGIC_1;
    h->version = FO_VERSION;
    h->type = type;
    h->sender = sender;
    h->seq = seq;
    h->epoch = epoch;
    h->t_mono_ns = t_mono_ns;
}

size_t fo_packet_size(uint8_t type)
{
    switch (type) {
    case FO_TYPE_HEARTBEAT:      return sizeof(fo_heartbeat_t);
    case FO_TYPE_SENSOR:         return sizeof(fo_sensor_t);
    case FO_TYPE_COMMAND:        return sizeof(fo_command_t);
    case FO_TYPE_COMMAND_RESULT: return sizeof(fo_command_result_t);
    default:                     return 0;
    }
}

enum fo_check fo_check_packet(const void *buf, size_t len, uint8_t *type_out)
{
    fo_header_t h;

    if (len < sizeof h)
        return FO_ERR_SHORT;
    memcpy(&h, buf, sizeof h);
    if (h.magic[0] != FO_MAGIC_0 || h.magic[1] != FO_MAGIC_1)
        return FO_ERR_MAGIC;
    if (h.version != FO_VERSION)
        return FO_ERR_VERSION;
    size_t want = fo_packet_size(h.type);
    if (want == 0)
        return FO_ERR_TYPE;
    if (len != want)
        return FO_ERR_SIZE;
    if (type_out)
        *type_out = h.type;
    return FO_OK;
}

static int valid_sender(uint8_t s)
{
    return s <= FO_SENDER_NODE_B;
}

/* Checks order: header (short, magic, version, type, size), expected type,
 * enumerated fields, app_len. rig/rig/protocol.py follows the same order. */
static enum fo_check decode_as(const void *buf, size_t len, uint8_t type, void *out,
                               size_t out_size)
{
    uint8_t got;
    enum fo_check c = fo_check_packet(buf, len, &got);

    if (c != FO_OK)
        return c;
    if (got != type)
        return FO_ERR_TYPE;
    memcpy(out, buf, out_size);
    if (!valid_sender(((const fo_header_t *)out)->sender))
        return FO_ERR_FIELD;
    return FO_OK;
}

enum fo_check fo_decode_heartbeat(const void *buf, size_t len, fo_heartbeat_t *out)
{
    enum fo_check c = decode_as(buf, len, FO_TYPE_HEARTBEAT, out, sizeof *out);

    if (c != FO_OK)
        return c;
    if (out->role > FO_ROLE_HALTED)
        return FO_ERR_FIELD;
    if (out->health != FO_HEALTH_OK && out->health != FO_HEALTH_DEGRADED &&
        out->health != FO_HEALTH_YIELD)
        return FO_ERR_FIELD;
    return FO_OK;
}

enum fo_check fo_decode_sensor(const void *buf, size_t len, fo_sensor_t *out)
{
    enum fo_check c = decode_as(buf, len, FO_TYPE_SENSOR, out, sizeof *out);

    if (c != FO_OK)
        return c;
    if (!valid_sender(out->owner) || out->crashed > 1)
        return FO_ERR_FIELD;
    if (out->app_len > FO_APP_MAX)
        return FO_ERR_APP_LEN;
    return FO_OK;
}

enum fo_check fo_decode_command(const void *buf, size_t len, fo_command_t *out)
{
    enum fo_check c = decode_as(buf, len, FO_TYPE_COMMAND, out, sizeof *out);

    if (c != FO_OK)
        return c;
    if (out->app_len > FO_APP_MAX)
        return FO_ERR_APP_LEN;
    return FO_OK;
}

enum fo_check fo_decode_command_result(const void *buf, size_t len,
                                       fo_command_result_t *out)
{
    enum fo_check c = decode_as(buf, len, FO_TYPE_COMMAND_RESULT, out, sizeof *out);

    if (c != FO_OK)
        return c;
    if (out->result > FO_CMD_REJECTED_CRASHED || !valid_sender(out->owner))
        return FO_ERR_FIELD;
    return FO_OK;
}

const char *fo_check_name(enum fo_check c)
{
    switch (c) {
    case FO_OK:          return "ok";
    case FO_ERR_SHORT:   return "short";
    case FO_ERR_MAGIC:   return "magic";
    case FO_ERR_VERSION: return "version";
    case FO_ERR_TYPE:    return "type";
    case FO_ERR_SIZE:    return "size";
    case FO_ERR_FIELD:   return "field";
    case FO_ERR_APP_LEN: return "app_len";
    }
    return "unknown";
}
