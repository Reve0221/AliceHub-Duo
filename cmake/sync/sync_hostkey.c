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
#ifdef _WIN32
#include <io.h>
#else
#include <pthread.h>
#include <sys/file.h>
#include <unistd.h>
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
    errno = EINVAL;
    FILE *fp = wpath && wmode ? _wfopen(wpath, wmode) : NULL;
    int saved_errno = errno;
    free(wpath);
    free(wmode);
    errno = saved_errno;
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
    return rename(from, to) == 0;
}
#endif

/* 锁文件不参与替换，锁覆盖首次信任检查、读取旧条目和提交新文件。 */
static FILE *lock_database(void)
{
    size_t size = strlen(known_hosts_path) + sizeof(".lock");
    char *path = malloc(size);
    if (!path)
        return NULL;
    snprintf(path, size, "%s.lock", known_hosts_path);
    FILE *guard = open_utf8(path, "a+b");
    free(path);
    if (!guard)
        return NULL;
#ifdef _WIN32
    OVERLAPPED offset = {0};
    if (LockFileEx((HANDLE)_get_osfhandle(_fileno(guard)), LOCKFILE_EXCLUSIVE_LOCK, 0, 1, 0, &offset))
        return guard;
#else
    do {
        if (!flock(fileno(guard), LOCK_EX))
            return guard;
    } while (errno == EINTR);
#endif
    fclose(guard);
    return NULL;
}

static bool flush_to_disk(FILE *fp)
{
    if (fflush(fp))
        return false;
#ifdef _WIN32
    return !_commit(_fileno(fp));
#else
    return !fsync(fileno(fp));
#endif
}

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

typedef enum { HOST_IO_ERROR, HOST_ABSENT, HOST_FOUND } HostLookup;

static HostLookup find_locked(const char *host, int port, KnownHost *out)
{
    if (!known_hosts_path)
        return HOST_ABSENT;
    FILE *fp = open_utf8(known_hosts_path, "r");
    if (!fp)
        return errno == ENOENT ? HOST_ABSENT : HOST_IO_ERROR;
    char line[KNOWN_HOSTS_LINE];
    HostLookup result = HOST_ABSENT;
    while (fgets(line, sizeof(line), fp)) {
        if (!parse_line(line, out)) {
            result = HOST_IO_ERROR;
            break;
        }
        if (same_server(out, host, port)) {
            result = HOST_FOUND;
            break;
        }
    }
    bool failed = ferror(fp);
    return fclose(fp) || failed ? HOST_IO_ERROR : result;
}

static bool store_locked(const char *host, int port, const char *type, const char *fingerprint)
{
    static unsigned long sequence; /* 受 hostkey_mutex 保护。 */
#ifdef _WIN32
    unsigned long pid = GetCurrentProcessId();
#else
    unsigned long pid = (unsigned long)getpid();
#endif
    size_t size = strlen(known_hosts_path) + sizeof(".tmp.") + 2 * 20 + 1;
    char *staged = malloc(size);
    if (!staged)
        return false;
    FILE *out;
    do {
        snprintf(staged, size, "%s.tmp.%lu.%lu", known_hosts_path, pid, ++sequence);
        out = open_utf8(staged, "wx");
    } while (!out && errno == EEXIST);
    if (!out) {
        free(staged);
        return false;
    }

    FILE *in = open_utf8(known_hosts_path, "r");
    bool ok = in || errno == ENOENT;
    if (in) {
        char line[KNOWN_HOSTS_LINE];
        KnownHost entry;
        while (ok && fgets(line, sizeof(line), in)) {
            ok = parse_line(line, &entry);
            if (ok && !same_server(&entry, host, port))
                ok = fprintf(out, "%s %d %s %s\n", entry.host, entry.port, entry.type, entry.fingerprint) > 0;
        }
        ok = ok && !ferror(in);
        ok = !fclose(in) && ok;
    }
    ok = ok && fprintf(out, "%s %d %s %s\n", host, port, type, fingerprint) > 0 && flush_to_disk(out);
    ok = !fclose(out) && ok && replace_utf8(staged, known_hosts_path);
    if (!ok)
        remove(staged);
    free(staged);
    return ok;
}

bool alice_sync_known_host_type(const char *host, int port, char out[ALICE_SYNC_HOSTKEY_TYPE_SIZE])
{
    KnownHost entry;
    hostkey_lock();
    bool found = find_locked(host, port, &entry) == HOST_FOUND;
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
        hostkey_unlock();
        return ALICE_SYNC_OK;
    }
    FILE *guard = lock_database();
    HostLookup status = guard ? find_locked(host, port, &entry) : HOST_IO_ERROR;
    if (status == HOST_IO_ERROR) {
        rc = ALICE_SYNC_ERR_IO;
    } else if (status == HOST_ABSENT) {
        if (!store_locked(host, port, type, fingerprint))
            rc = ALICE_SYNC_ERR_IO;
    } else if (strcmp(entry.fingerprint, fingerprint) != 0) {
        time_t now = time(NULL);
        bool shown = unconfirmed.port == port && !alice_sync_strcasecmp(unconfirmed.host, host) &&
                     !strcmp(unconfirmed.fingerprint, fingerprint) &&
                     now >= unconfirmed.shown_at && now - unconfirmed.shown_at <= CONFIRM_SECONDS;
        if (user_test && shown) {
            if (store_locked(host, port, type, fingerprint))
                memset(&unconfirmed, 0, sizeof(unconfirmed));
            else
                rc = ALICE_SYNC_ERR_IO;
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
    if (rc == ALICE_SYNC_ERR_IO)
        alice_sync_set_err(err, err_cap, "Cannot access the SSH known hosts file. Connection stopped.");
    if (guard)
        fclose(guard);
    hostkey_unlock();
    return rc;
}
