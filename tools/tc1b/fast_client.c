/* TC1b open-loop non-blocking epoll HTTP/1.0 client (isolated Mininet lab only).
 * Mirrors tc01_rps_ladder.py contract (Connection: close, no retry, VIP 10.0.0.100:80,
 * non-host namespace guard, identical JSON output schema) with microsecond pacing
 * and WORKER_LIMIT=2048 per client to remove Python asyncio client bottlenecks.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define MAX_FDS 65536
#define MAX_EVENTS 1024
#define WORKER_LIMIT 2048
#define TEST_SECONDS 3
#define MAX_JITTER_NS 100000000LL
#define TIMEOUT_NS 1500000000LL
#define RESP_BUF_CAP 2048

static const char *LAB_CLIENTS[3] = {"10.0.0.1", "10.0.0.2", "10.0.0.3"};
static const int APPROVED_RATES[] = {
    200, 400, 500, 600, 800,
    1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000
};
static const char HTTP_REQ[] =
    "GET / HTTP/1.0\r\n"
    "Host: 10.0.0.100\r\n"
    "Connection: close\r\n"
    "\r\n";

enum req_state {
    RST_UNUSED = 0,
    RST_CONNECTING = 1,
    RST_WRITING = 2,
    RST_READING = 3,
};

struct req_slot {
    enum req_state state;
    int64_t started_ns;
    size_t write_off;
    size_t read_len;
    int sent_counted;
    char buf[RESP_BUF_CAP];
};

static struct req_slot g_slots[MAX_FDS];
static double *g_lats = NULL;
static size_t g_lats_len = 0;
static size_t g_lats_cap = 0;

static long g_cnt_s1 = 0;
static long g_cnt_s2 = 0;
static long g_cnt_s3 = 0;
static long g_cnt_miss = 0;
static long g_cnt_timeout = 0;
static long g_cnt_transport = 0;
static long g_cnt_http_err = 0;
static long g_cnt_bad_backend = 0;
static long g_cnt_bad_resp = 0;
static long g_http_sent = 0;

static int64_t mono_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static void raise_nofile(void) {
    struct rlimit rl;
    if (getrlimit(RLIMIT_NOFILE, &rl) == 0) {
        rlim_t target = 65536;
        if (rl.rlim_max != RLIM_INFINITY && target > rl.rlim_max) {
            target = rl.rlim_max;
        }
        if (rl.rlim_cur < target) {
            rl.rlim_cur = target;
            (void)setrlimit(RLIMIT_NOFILE, &rl);
        }
    }
}

static int rate_allowed(int rate) {
    size_t n = sizeof(APPROVED_RATES) / sizeof(APPROVED_RATES[0]);
    for (size_t i = 0; i < n; i++) {
        if (APPROVED_RATES[i] == rate) return 1;
    }
    return 0;
}

static int check_lab_namespace(int client_idx) {
    struct stat self_ns, init_ns;
    if (stat("/proc/self/ns/net", &self_ns) != 0 || stat("/proc/1/ns/net", &init_ns) != 0) {
        fprintf(stderr, "TC1b requires a non-host network namespace (cannot inspect /proc/1/ns/net)\n");
        return -1;
    }
    if (self_ns.st_ino == init_ns.st_ino) {
        fprintf(stderr, "TC1b requires a non-host network namespace\n");
        return -1;
    }
    char ifname[IFNAMSIZ];
    snprintf(ifname, sizeof(ifname), "c%d-eth0", client_idx + 1);
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) {
        perror("socket SIOCGIFADDR");
        return -1;
    }
    struct ifreq ifr;
    memset(&ifr, 0, sizeof(ifr));
    memcpy(ifr.ifr_name, ifname, strlen(ifname) + 1);
    if (ioctl(fd, SIOCGIFADDR, &ifr) != 0) {
        fprintf(stderr, "expected Mininet client interface missing: %s\n", ifname);
        close(fd);
        return -1;
    }
    close(fd);
    struct sockaddr_in *sin = (struct sockaddr_in *)&ifr.ifr_addr;
    char actual[INET_ADDRSTRLEN];
    if (!inet_ntop(AF_INET, &sin->sin_addr, actual, sizeof(actual))) {
        return -1;
    }
    if (strcmp(actual, LAB_CLIENTS[client_idx]) != 0) {
        fprintf(stderr, "unexpected lab source address: %s != %s\n", actual, LAB_CLIENTS[client_idx]);
        return -1;
    }
    return 0;
}

static void record_lat(int64_t elapsed_ns) {
    if (g_lats_len == g_lats_cap) {
        size_t ncap = g_lats_cap ? g_lats_cap * 2 : 4096;
        double *nl = realloc(g_lats, ncap * sizeof(double));
        if (!nl) return;
        g_lats = nl;
        g_lats_cap = ncap;
    }
    double ms = (double)elapsed_ns / 1000000.0;
    g_lats[g_lats_len++] = ms;
}

static const char *find_header_value(const char *hdrs, size_t hdr_len, const char *name, char *out, size_t out_cap) {
    size_t nlen = strlen(name);
    const char *p = hdrs;
    const char *end = hdrs + hdr_len;
    while (p < end) {
        const char *eol = memchr(p, '\n', (size_t)(end - p));
        const char *line_end = eol ? eol : end;
        if (line_end > p && line_end[-1] == '\r') line_end--;
        if ((size_t)(line_end - p) > nlen && p[nlen] == ':') {
            int match = 1;
            for (size_t i = 0; i < nlen; i++) {
                if (tolower((unsigned char)p[i]) != tolower((unsigned char)name[i])) {
                    match = 0;
                    break;
                }
            }
            if (match) {
                const char *v = p + nlen + 1;
                while (v < line_end && (*v == ' ' || *v == '\t')) v++;
                while (line_end > v && (line_end[-1] == ' ' || line_end[-1] == '\t')) line_end--;
                size_t vlen = (size_t)(line_end - v);
                if (vlen >= out_cap) vlen = out_cap - 1;
                memcpy(out, v, vlen);
                out[vlen] = '\0';
                return out;
            }
        }
        p = eol ? eol + 1 : end;
    }
    return NULL;
}

static int parse_and_classify(const char *buf, size_t len, int64_t elapsed_ns) {
    const char *sep = NULL;
    for (size_t i = 0; i + 3 < len; i++) {
        if (buf[i] == '\r' && buf[i + 1] == '\n' && buf[i + 2] == '\r' && buf[i + 3] == '\n') {
            sep = buf + i;
            break;
        }
    }
    if (!sep) return 0;
    size_t hdr_len = (size_t)(sep - buf);
    const char *body = sep + 4;
    size_t body_have = len - (hdr_len + 4);

    char cl_val[32];
    if (!find_header_value(buf, hdr_len, "content-length", cl_val, sizeof(cl_val))) {
        g_cnt_bad_resp++;
        return 1;
    }
    char *endp = NULL;
    long cl = strtol(cl_val, &endp, 10);
    if (!endp || *endp != '\0' || cl <= 0 || cl > 4096) {
        g_cnt_bad_resp++;
        return 1;
    }
    if ((long)body_have < cl) {
        return 0;
    }

    if (hdr_len < 12 || strncmp(buf, "HTTP/1.", 7) != 0) {
        g_cnt_http_err++;
        return 1;
    }
    const char *sp = memchr(buf, ' ', hdr_len);
    if (!sp || (size_t)(buf + hdr_len - sp) < 4 || strncmp(sp + 1, "200", 3) != 0) {
        g_cnt_http_err++;
        return 1;
    }

    char bid[32];
    if (!find_header_value(buf, hdr_len, "x-backend-id", bid, sizeof(bid))) {
        g_cnt_bad_backend++;
        return 1;
    }
    int bidx = -1;
    if (strcmp(bid, "s1") == 0) bidx = 0;
    else if (strcmp(bid, "s2") == 0) bidx = 1;
    else if (strcmp(bid, "s3") == 0) bidx = 2;
    else {
        g_cnt_bad_backend++;
        return 1;
    }

    char bcopy[4097];
    memcpy(bcopy, body, (size_t)cl);
    bcopy[cl] = '\0';
    char pat1[64], pat2[64];
    snprintf(pat1, sizeof(pat1), "\"backend\": \"%s\"", bid);
    snprintf(pat2, sizeof(pat2), "\"backend\":\"%s\"", bid);
    if (!strstr(bcopy, pat1) && !strstr(bcopy, pat2)) {
        g_cnt_bad_resp++;
        return 1;
    }

    if (bidx == 0) g_cnt_s1++;
    else if (bidx == 1) g_cnt_s2++;
    else g_cnt_s3++;
    record_lat(elapsed_ns);
    return 1;
}

static void finish_slot(int epfd, int fd, int *in_flight) {
    if (fd >= 0 && fd < MAX_FDS && g_slots[fd].state != RST_UNUSED) {
        g_slots[fd].state = RST_UNUSED;
        (*in_flight)--;
    }
    (void)epoll_ctl(epfd, EPOLL_CTL_DEL, fd, NULL);
    close(fd);
}

static void try_write_req(int epfd, int fd, int *in_flight) {
    struct req_slot *s = &g_slots[fd];
    size_t req_len = sizeof(HTTP_REQ) - 1;
    while (s->write_off < req_len) {
        ssize_t w = write(fd, HTTP_REQ + s->write_off, req_len - s->write_off);
        if (w > 0) {
            s->write_off += (size_t)w;
        } else if (w < 0 && errno == EINTR) {
            continue;
        } else if (w < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct epoll_event ev = {.events = EPOLLOUT, .data.fd = fd};
            if (epoll_ctl(epfd, EPOLL_CTL_MOD, fd, &ev) != 0) {
                g_cnt_transport++;
                finish_slot(epfd, fd, in_flight);
            }
            return;
        } else {
            g_cnt_transport++;
            finish_slot(epfd, fd, in_flight);
            return;
        }
    }
    if (!s->sent_counted) {
        s->sent_counted = 1;
        g_http_sent++;
    }
    s->state = RST_READING;
    struct epoll_event ev = {.events = EPOLLIN, .data.fd = fd};
    if (epoll_ctl(epfd, EPOLL_CTL_MOD, fd, &ev) != 0) {
        g_cnt_transport++;
        finish_slot(epfd, fd, in_flight);
    }
}

int main(int argc, char **argv) {
    int client_idx = -1;
    int rate = -1;
    double start_s = -1.0;
    int loopback_port = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--client") == 0 && i + 1 < argc) {
            client_idx = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--rate") == 0 && i + 1 < argc) {
            rate = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--start") == 0 && i + 1 < argc) {
            start_s = strtod(argv[++i], NULL);
        } else if (strcmp(argv[i], "--allow-loopback-test") == 0 && i + 1 < argc) {
            loopback_port = atoi(argv[++i]);
        } else {
            fprintf(stderr, "unknown arg: %s\n", argv[i]);
            return 64;
        }
    }

    if (client_idx < 0 || client_idx > 2 || !rate_allowed(rate) || start_s <= 0.0) {
        fprintf(stderr, "invalid client/rate/start arguments\n");
        return 64;
    }

    const char *src_ip = loopback_port > 0 ? "127.0.0.1" : LAB_CLIENTS[client_idx];
    const char *dst_ip = loopback_port > 0 ? "127.0.0.1" : "10.0.0.100";
    int dst_port = loopback_port > 0 ? loopback_port : 80;

    if (loopback_port == 0) {
        if (check_lab_namespace(client_idx) != 0) {
            return 2;
        }
    }

    signal(SIGPIPE, SIG_IGN);
    raise_nofile();

    int64_t now0 = mono_ns();
    int64_t start_ns = (int64_t)(start_s * 1000000000.0);
    double delta_s = (double)(start_ns - now0) / 1000000000.0;
    if (delta_s < -0.05 || delta_s > 10.0) {
        fprintf(stderr, "supply a current lab-monotonic start (delta=%.3fs)\n", delta_s);
        return 64;
    }

    int64_t end_ns = start_ns + (int64_t)TEST_SECONDS * 1000000000LL;
    long total_stage = (long)rate * TEST_SECONDS;
    long planned = 0;
    for (long idx = client_idx; idx < total_stage; idx += 3) planned++;

    struct sockaddr_in src_addr, dst_addr;
    memset(&src_addr, 0, sizeof(src_addr));
    src_addr.sin_family = AF_INET;
    src_addr.sin_port = 0;
    inet_pton(AF_INET, src_ip, &src_addr.sin_addr);

    memset(&dst_addr, 0, sizeof(dst_addr));
    dst_addr.sin_family = AF_INET;
    dst_addr.sin_port = htons((uint16_t)dst_port);
    inet_pton(AF_INET, dst_ip, &dst_addr.sin_addr);

    int epfd = epoll_create1(EPOLL_CLOEXEC);
    if (epfd < 0) {
        perror("epoll_create1");
        return 1;
    }

    while (mono_ns() < start_ns - 1000000LL) {
        struct timespec req = {.tv_sec = 0, .tv_nsec = 500000};
        nanosleep(&req, NULL);
    }

    struct epoll_event events[MAX_EVENTS];
    long next_seq = client_idx;
    int in_flight = 0;
    int max_seen_fd = 0;
    int64_t last_sweep = mono_ns();
    int one = 1;

    while (next_seq < total_stage || in_flight > 0) {
        int64_t now = mono_ns();

        while (next_seq < total_stage) {
            int64_t due_ns = start_ns + (next_seq * 1000000000LL) / rate;
            if (due_ns > now) break;
            next_seq += 3;

            if (now >= end_ns || (now - due_ns) > MAX_JITTER_NS || in_flight >= WORKER_LIMIT) {
                g_cnt_miss++;
                continue;
            }

            int fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
            if (fd < 0) {
                g_cnt_transport++;
                continue;
            }
            if (fd >= MAX_FDS) {
                close(fd);
                g_cnt_transport++;
                continue;
            }
            (void)setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
            if (bind(fd, (struct sockaddr *)&src_addr, sizeof(src_addr)) != 0) {
                close(fd);
                g_cnt_transport++;
                continue;
            }
            int rc = connect(fd, (struct sockaddr *)&dst_addr, sizeof(dst_addr));
            if (rc != 0 && errno != EINPROGRESS) {
                close(fd);
                g_cnt_transport++;
                continue;
            }

            struct req_slot *s = &g_slots[fd];
            s->started_ns = now;
            s->write_off = 0;
            s->read_len = 0;
            s->sent_counted = 0;
            in_flight++;
            if (fd > max_seen_fd) max_seen_fd = fd;

            if (rc == 0) {
                s->state = RST_WRITING;
                struct epoll_event ev = {.events = EPOLLOUT, .data.fd = fd};
                if (epoll_ctl(epfd, EPOLL_CTL_ADD, fd, &ev) != 0) {
                    g_cnt_transport++;
                    finish_slot(epfd, fd, &in_flight);
                } else {
                    try_write_req(epfd, fd, &in_flight);
                }
            } else {
                s->state = RST_CONNECTING;
                struct epoll_event ev = {.events = EPOLLOUT, .data.fd = fd};
                if (epoll_ctl(epfd, EPOLL_CTL_ADD, fd, &ev) != 0) {
                    g_cnt_transport++;
                    finish_slot(epfd, fd, &in_flight);
                }
            }
        }

        int wait_ms = 10;
        if (next_seq < total_stage) {
            int64_t next_due = start_ns + (next_seq * 1000000000LL) / rate;
            int64_t rem_ns = next_due - mono_ns();
            if (rem_ns <= 0) {
                wait_ms = 0;
            } else if (rem_ns < 1000000LL) {
                wait_ms = 0;
            } else {
                int64_t rem_ms = rem_ns / 1000000LL;
                wait_ms = rem_ms > 5 ? 5 : (int)rem_ms;
            }
        }

        int n = epoll_wait(epfd, events, MAX_EVENTS, wait_ms);
        if (n < 0) {
            if (errno == EINTR) continue;
            break;
        }
        now = mono_ns();

        for (int i = 0; i < n; i++) {
            int fd = events[i].data.fd;
            uint32_t mask = events[i].events;
            if (fd < 0 || fd >= MAX_FDS || g_slots[fd].state == RST_UNUSED) continue;

            struct req_slot *s = &g_slots[fd];
            if (s->state == RST_CONNECTING) {
                int so_err = 0;
                socklen_t slen = sizeof(so_err);
                if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &so_err, &slen) != 0 || so_err != 0) {
                    g_cnt_transport++;
                    finish_slot(epfd, fd, &in_flight);
                    continue;
                }
                s->state = RST_WRITING;
                try_write_req(epfd, fd, &in_flight);
            } else if (s->state == RST_WRITING && (mask & EPOLLOUT)) {
                try_write_req(epfd, fd, &in_flight);
            } else if (s->state == RST_READING) {
                int closed = 0;
                int errored = 0;
                for (;;) {
                    size_t avail = RESP_BUF_CAP - 1 - s->read_len;
                    if (avail == 0) {
                        closed = 1;
                        break;
                    }
                    ssize_t r = read(fd, s->buf + s->read_len, avail);
                    if (r > 0) {
                        s->read_len += (size_t)r;
                        s->buf[s->read_len] = '\0';
                        if (parse_and_classify(s->buf, s->read_len, now - s->started_ns)) {
                            finish_slot(epfd, fd, &in_flight);
                            closed = 2;
                            break;
                        }
                    } else if (r == 0) {
                        closed = 1;
                        break;
                    } else {
                        if (errno == EAGAIN || errno == EWOULDBLOCK) break;
                        if (errno == EINTR) continue;
                        errored = 1;
                        break;
                    }
                }
                if (closed == 1) {
                    if (!parse_and_classify(s->buf, s->read_len, now - s->started_ns)) {
                        g_cnt_transport++;
                    }
                    finish_slot(epfd, fd, &in_flight);
                } else if (errored) {
                    g_cnt_transport++;
                    finish_slot(epfd, fd, &in_flight);
                }
            }
        }

        if (n == 0 && wait_ms == 0 && next_seq < total_stage) {
            struct timespec tiny = {.tv_sec = 0, .tv_nsec = 50000};
            nanosleep(&tiny, NULL);
        }

        if (now - last_sweep >= 10000000LL) {
            last_sweep = now;
            for (int fd = 0; fd <= max_seen_fd; fd++) {
                if (g_slots[fd].state != RST_UNUSED && (now - g_slots[fd].started_ns) >= TIMEOUT_NS) {
                    g_cnt_timeout++;
                    finish_slot(epfd, fd, &in_flight);
                }
            }
        }
    }

    close(epfd);

    printf("{\"client\": %d, \"target_rps\": %d, \"planned\": %ld, \"counts\": {", client_idx, rate, planned);
    int first = 1;
    #define EMIT_CNT(k, v) do { if ((v) > 0) { printf("%s\"%s\": %ld", first ? "" : ", ", (k), (v)); first = 0; } } while (0)
    EMIT_CNT("s1", g_cnt_s1);
    EMIT_CNT("s2", g_cnt_s2);
    EMIT_CNT("s3", g_cnt_s3);
    EMIT_CNT("generator_miss", g_cnt_miss);
    EMIT_CNT("timeout", g_cnt_timeout);
    EMIT_CNT("transport_or_response_error", g_cnt_transport);
    EMIT_CNT("http_error", g_cnt_http_err);
    EMIT_CNT("bad_backend", g_cnt_bad_backend);
    EMIT_CNT("bad_response", g_cnt_bad_resp);
    #undef EMIT_CNT
    printf("}, \"http_sent\": %ld, \"lat_ms\": [", g_http_sent);
    for (size_t i = 0; i < g_lats_len; i++) {
        printf("%s%.3f", i ? ", " : "", g_lats[i]);
    }
    printf("]}\n");

    free(g_lats);
    return 0;
}
