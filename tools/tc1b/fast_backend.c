/* TC1b high-backlog single-thread epoll HTTP/1.0 backend (lab-only).
 * Replaces Python ThreadingHTTPServer (listen(5) + thread/req) while returning
 * the exact same HTTP 200 JSON + X-Backend-Id contract for s1/s2/s3.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define MAX_FDS 65536
#define MAX_EVENTS 1024
#define LISTEN_BACKLOG 4096
#define READ_BUF_CAP 512
#define IDLE_TIMEOUT_NS 5000000000LL

enum conn_state {
    ST_UNUSED = 0,
    ST_READING = 1,
    ST_WRITING = 2,
};

struct conn {
    enum conn_state state;
    size_t read_len;
    size_t write_off;
    int64_t last_ns;
    char buf[READ_BUF_CAP];
};

static struct conn g_conns[MAX_FDS];
static volatile sig_atomic_t g_stop = 0;

static void on_sig(int sig) {
    (void)sig;
    g_stop = 1;
}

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

static void close_conn(int epfd, int fd) {
    if (fd >= 0 && fd < MAX_FDS) {
        g_conns[fd].state = ST_UNUSED;
        g_conns[fd].read_len = 0;
        g_conns[fd].write_off = 0;
    }
    (void)epoll_ctl(epfd, EPOLL_CTL_DEL, fd, NULL);
    close(fd);
}

static int has_header_end(const char *buf, size_t len) {
    if (len < 4) return 0;
    for (size_t i = 0; i + 3 < len; i++) {
        if (buf[i] == '\r' && buf[i + 1] == '\n' && buf[i + 2] == '\r' && buf[i + 3] == '\n') {
            return 1;
        }
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *host = "0.0.0.0";
    int port = 8080;
    const char *backend_id = getenv("BACKEND_ID");
    if (!backend_id) backend_id = "unknown";

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--host") == 0 && i + 1 < argc) {
            host = argv[++i];
        } else if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
            port = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--backend-id") == 0 && i + 1 < argc) {
            backend_id = argv[++i];
        } else {
            fprintf(stderr, "usage: %s --host IP --port PORT --backend-id s1|s2|s3\n", argv[0]);
            return 64;
        }
    }

    if (strcmp(backend_id, "s1") != 0 && strcmp(backend_id, "s2") != 0 && strcmp(backend_id, "s3") != 0) {
        fprintf(stderr, "invalid backend-id: %s\n", backend_id);
        return 64;
    }

    signal(SIGPIPE, SIG_IGN);
    signal(SIGTERM, on_sig);
    signal(SIGINT, on_sig);
    raise_nofile();

    char body[128];
    int body_len = snprintf(body, sizeof(body), "{\"backend\": \"%s\", \"path\": \"/\"}", backend_id);
    char resp[512];
    int resp_len = snprintf(
        resp, sizeof(resp),
        "HTTP/1.0 200 OK\r\n"
        "Server: P4LoadBalancerData/1.0-epoll\r\n"
        "Content-Type: application/json\r\n"
        "Content-Length: %d\r\n"
        "X-Backend-Id: %s\r\n"
        "Connection: close\r\n"
        "\r\n%s",
        body_len, backend_id, body
    );
    if (resp_len <= 0 || resp_len >= (int)sizeof(resp)) {
        fprintf(stderr, "failed to format response\n");
        return 1;
    }

    int listen_fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (listen_fd < 0) {
        perror("socket");
        return 1;
    }
    int one = 1;
    (void)setsockopt(listen_fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    (void)setsockopt(listen_fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host, &addr.sin_addr) != 1) {
        fprintf(stderr, "invalid bind host: %s\n", host);
        close(listen_fd);
        return 64;
    }
    if (bind(listen_fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        perror("bind");
        close(listen_fd);
        return 1;
    }
    if (listen(listen_fd, LISTEN_BACKLOG) != 0) {
        perror("listen");
        close(listen_fd);
        return 1;
    }

    int epfd = epoll_create1(EPOLL_CLOEXEC);
    if (epfd < 0) {
        perror("epoll_create1");
        close(listen_fd);
        return 1;
    }
    struct epoll_event ev;
    ev.events = EPOLLIN;
    ev.data.fd = listen_fd;
    if (epoll_ctl(epfd, EPOLL_CTL_ADD, listen_fd, &ev) != 0) {
        perror("epoll_ctl listen");
        close(epfd);
        close(listen_fd);
        return 1;
    }

    struct epoll_event events[MAX_EVENTS];
    int max_seen_fd = listen_fd;
    int64_t last_sweep = mono_ns();

    while (!g_stop) {
        int n = epoll_wait(epfd, events, MAX_EVENTS, 250);
        int64_t now = mono_ns();
        if (n < 0) {
            if (errno == EINTR) continue;
            break;
        }
        for (int i = 0; i < n; i++) {
            int fd = events[i].data.fd;
            uint32_t mask = events[i].events;

            if (fd == listen_fd) {
                for (;;) {
                    int cfd = accept4(listen_fd, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC);
                    if (cfd < 0) {
                        if (errno == EAGAIN || errno == EWOULDBLOCK) break;
                        if (errno == EINTR) continue;
                        break;
                    }
                    if (cfd >= MAX_FDS) {
                        close(cfd);
                        continue;
                    }
                    (void)setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
                    g_conns[cfd].state = ST_READING;
                    g_conns[cfd].read_len = 0;
                    g_conns[cfd].write_off = 0;
                    g_conns[cfd].last_ns = now;
                    if (cfd > max_seen_fd) max_seen_fd = cfd;
                    struct epoll_event cev;
                    cev.events = EPOLLIN;
                    cev.data.fd = cfd;
                    if (epoll_ctl(epfd, EPOLL_CTL_ADD, cfd, &cev) != 0) {
                        close_conn(epfd, cfd);
                    }
                }
                continue;
            }

            if (fd < 0 || fd >= MAX_FDS || g_conns[fd].state == ST_UNUSED) {
                close(fd);
                continue;
            }
            if (mask & (EPOLLERR | EPOLLHUP)) {
                close_conn(epfd, fd);
                continue;
            }

            struct conn *c = &g_conns[fd];
            c->last_ns = now;

            if (c->state == ST_READING && (mask & EPOLLIN)) {
                int done_read = 0;
                int bad = 0;
                for (;;) {
                    size_t avail = READ_BUF_CAP - c->read_len;
                    if (avail == 0) {
                        done_read = 1;
                        break;
                    }
                    ssize_t r = read(fd, c->buf + c->read_len, avail);
                    if (r > 0) {
                        c->read_len += (size_t)r;
                        if (has_header_end(c->buf, c->read_len)) {
                            done_read = 1;
                            break;
                        }
                    } else if (r == 0) {
                        bad = 1;
                        break;
                    } else {
                        if (errno == EAGAIN || errno == EWOULDBLOCK) break;
                        if (errno == EINTR) continue;
                        bad = 1;
                        break;
                    }
                }
                if (bad) {
                    close_conn(epfd, fd);
                    continue;
                }
                if (done_read) {
                    c->state = ST_WRITING;
                    c->write_off = 0;
                    ssize_t w = write(fd, resp, (size_t)resp_len);
                    if (w == resp_len) {
                        close_conn(epfd, fd);
                        continue;
                    } else if (w > 0) {
                        c->write_off = (size_t)w;
                    } else if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
                        close_conn(epfd, fd);
                        continue;
                    }
                    struct epoll_event wev;
                    wev.events = EPOLLOUT;
                    wev.data.fd = fd;
                    if (epoll_ctl(epfd, EPOLL_CTL_MOD, fd, &wev) != 0) {
                        close_conn(epfd, fd);
                    }
                }
            } else if (c->state == ST_WRITING && (mask & EPOLLOUT)) {
                ssize_t w = write(fd, resp + c->write_off, (size_t)resp_len - c->write_off);
                if (w > 0) {
                    c->write_off += (size_t)w;
                    if (c->write_off >= (size_t)resp_len) {
                        close_conn(epfd, fd);
                    }
                } else if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
                    close_conn(epfd, fd);
                }
            }
        }

        if (now - last_sweep >= 1000000000LL) {
            last_sweep = now;
            for (int fd = 0; fd <= max_seen_fd; fd++) {
                if (g_conns[fd].state != ST_UNUSED && now - g_conns[fd].last_ns > IDLE_TIMEOUT_NS) {
                    close_conn(epfd, fd);
                }
            }
        }
    }

    for (int fd = 0; fd <= max_seen_fd; fd++) {
        if (g_conns[fd].state != ST_UNUSED) close_conn(epfd, fd);
    }
    close(epfd);
    close(listen_fd);
    return 0;
}
