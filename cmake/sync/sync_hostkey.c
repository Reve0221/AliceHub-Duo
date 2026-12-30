/* SSH host keys for SFTP, trusted on first use.
 *
 * The platform names a file with alice_sync_set_known_hosts_file(). The first connection to a server
 * stores its key fingerprint there; a different key is refused before any credential is sent. A user
 * who did replace the server accepts the new key by running the connection test twice: the first run
 * shows the new fingerprint, and only a second one that meets the same key stores it. Saves are never
 * synced over an unconfirmed key.
 *
 * One line per server: "<host> <port> <key type> <fingerprint>". */
#include "sync_internal.h"

#include <ctype.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifndef _WIN32
#include <pthread.h>
#endif

#define KNOWN_HOSTS_LINE 512
#define CONFIRM_SECONDS 300

static char *known_hosts_path;
static struct {
    char host[ALICE_SYNC_HOST_SIZE];
    int port;
    char fingerprint[ALICE_SYNC_FINGERPRINT_SIZE];
    time_t shown_at;
} unconfirmed;

#ifdef _WIN32
static SRWLOCK hostkey_mutex = SRWLOCK_INIT;
static void hostkey_lock(void) { AcquireSRWLockExclusive(&hostkey_mutex); }
static void hostkey_unlock(void) { ReleaseSRWLockExclusive(&hostkey_mutex); }

static wchar_t *wide(const char *utf8)
{
    int n = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, NULL, 0);
    wchar_t *out = n > 0 ? malloc((size_t)n * sizeof(*out)) : NULL;
    if (out && MultiByteToWideChar(CP_UTF8, 0, utf8, -1, out, n) <= 0) {
        free(out);
        return NULL;
    }
    return out;
}

static FILE *open_utf8(const char *path, const char *mode)
{
    wchar_t *wpath = wide(path), *wmode = wide(mode);
    FILE *fp = wpath && wmode ? _wfopen(wpath, wmode) : NULL;
    free(wpath);
    free(wmode);
    return fp;
}

static bool replace_utf8(const char *from, const char *to)
{
    wchar_t *wfrom = wide(from), *wto = wide(to);
    bool ok = wfrom && wto && MoveFileExW(wfrom, wto, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
    free(wfrom);
    free(wto);
    return ok;
}
#else
static pthread_mutex_t hostkey_mutex = PTHREAD_MUTEX_INITIALIZER;
static void hostkey_lock(void) { pthread_mutex_lock(&hostkey_mutex); }
static void hostkey_unlock(void) { pthread_mutex_unlock(&hostkey_mutex); }
static FILE *open_utf8(const char *path, const char *mode) { return fopen(path, mode); }

static bool replace_utf8(const char *from, const char *to)
{
    /* Consoles refuse to rename over an existing file. */
    return !rename(from, to) || (!remove(to) && !rename(from, to));
}
#endif

void alice_sync_set_known_hosts_file(const char *path)
{
    char *copy = NULL;
    if (path && *path) {
        size_t size = strlen(path) + 1;
        copy = malloc(size);
        if (!copy)
            return;
        memcpy(copy, path, size);
    }
    hostkey_lock();
    free(known_hosts_path);
    known_hosts_path = copy;
    hostkey_unlock();
}

typedef struct {
    char host[ALICE_SYNC_HOST_SIZE];
    int port;
    char type[ALICE_SYNC_HOSTKEY_TYPE_SIZE];
    char fingerprint[ALICE_SYNC_FINGERPRINT_SIZE];
} KnownHost;

static bool parse_line(const char *line, KnownHost *out)
{
    /* The widths are the buffer sizes above minus one. */
    return sscanf(line, "%255s %d %47s %63s", out->host, &out->port, out->type, out->fingerprint) == 4;
}

static bool same_server(const KnownHost *entry, const char *host, int port)
{
    return entry->port == port && !alice_sync_strcasecmp(entry->host, host);
}

static bool find_locked(const char *host, int port, KnownHost *out)
{
    FILE *fp = known_hosts_path ? open_utf8(known_hosts_path, "r") : NULL;
    if (!fp)
        return false;
    char line[KNOWN_HOSTS_LINE];
    bool found = false;
    while (!found && fgets(line, sizeof(line), fp))
        found = parse_line(line, out) && same_server(out, host, port);
    fclose(fp);
    return found;
}

/* Failing to store a key only means that the next connection trusts the server anew. */
static void store_locked(const char *host, int port, const char *type, const char *fingerprint)
{
    size_t size = strlen(known_hosts_path) + sizeof(".tmp");
    char *staged = malloc(size);
    if (!staged)
        return;
    snprintf(staged, size, "%s.tmp", known_hosts_path);
    FILE *out = open_utf8(staged, "w");
    if (out) {
        bool ok = true;
        FILE *in = open_utf8(known_hosts_path, "r");
        if (in) {
            char line[KNOWN_HOSTS_LINE];
            KnownHost entry;
            while (ok && fgets(line, sizeof(line), in))
                if (parse_line(line, &entry) && !same_server(&entry, host, port))
                    ok = fprintf(out, "%s %d %s %s\n", entry.host, entry.port, entry.type, entry.fingerprint) > 0;
            ok = ok && !ferror(in);
            fclose(in);
        }
        ok = ok && fprintf(out, "%s %d %s %s\n", host, port, type, fingerprint) > 0;
        ok = !fclose(out) && ok;
        if (!ok || !replace_utf8(staged, known_hosts_path))
            remove(staged);
    }
    free(staged);
}

bool alice_sync_known_host_type(const char *host, int port, char out[ALICE_SYNC_HOSTKEY_TYPE_SIZE])
{
    KnownHost entry;
    hostkey_lock();
    bool found = find_locked(host, port, &entry);
    hostkey_unlock();
    if (found)
        memcpy(out, entry.type, sizeof(entry.type));
    return found;
}

AliceSyncResult alice_sync_check_host_key(const char *host, int port, const char *type, const char *fingerprint,
                                          bool user_test, char *err, size_t err_cap)
{
    AliceSyncResult rc = ALICE_SYNC_OK;
    KnownHost entry;
    hostkey_lock();
    if (!known_hosts_path) {
        /* This client does not store keys. */
    } else if (!find_locked(host, port, &entry)) {
        store_locked(host, port, type, fingerprint);
    } else if (strcmp(entry.fingerprint, fingerprint) != 0) {
        time_t now = time(NULL);
        bool shown = unconfirmed.port == port && !alice_sync_strcasecmp(unconfirmed.host, host) &&
                     !strcmp(unconfirmed.fingerprint, fingerprint) &&
                     now >= unconfirmed.shown_at && now - unconfirmed.shown_at <= CONFIRM_SECONDS;
        if (user_test && shown) {
            store_locked(host, port, type, fingerprint);
            memset(&unconfirmed, 0, sizeof(unconfirmed));
        } else {
            rc = ALICE_SYNC_ERR_HOST_KEY;
            if (user_test) {
                snprintf(unconfirmed.host, sizeof(unconfirmed.host), "%s", host);
                snprintf(unconfirmed.fingerprint, sizeof(unconfirmed.fingerprint), "%s", fingerprint);
                unconfirmed.port = port;
                unconfirmed.shown_at = now;
            }
            /* The hub shows at most 159 characters. */
            alice_sync_set_err(err, err_cap,
                               user_test ? "Server key changed to %s. If you replaced the server, test again to trust it."
                                         : "Server key changed to %s. Sync is stopped; run the connection test to review it.",
                               fingerprint);
        }
    }
    hostkey_unlock();
    return rc;
}
