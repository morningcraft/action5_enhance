/* Foundation-owned worker restrictions, installed before any capability code.
 * This is syscall/side-effect containment, not a general hostile-code sandbox.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <signal.h>
#if defined(__linux__)
#include <grp.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#define ACCEPT(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K, __NR_##n, 0, 1), BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_ALLOW)
#define READ_OPEN(n,arg) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,__NR_##n,0,4), \
 BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,args)+(arg)*8), \
 BPF_JUMP(BPF_JMP|BPF_JSET|BPF_K,O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|O_APPEND|(O_TMPFILE & ~O_DIRECTORY),0,1), \
 BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM), BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW)
#if defined(__aarch64__)
#define A5_AUDIT_ARCH AUDIT_ARCH_AARCH64
#elif defined(__x86_64__)
#define A5_AUDIT_ARCH AUDIT_ARCH_X86_64
#else
#error Unsupported native worker syscall architecture
#endif
int a5_capability_enter_policy(void) {
    if (geteuid()==0 && (setgroups(0,NULL) || setresgid(65534,65534,65534) ||
                         setresuid(65534,65534,65534))) return -1;
    if (prctl(PR_SET_PDEATHSIG,SIGKILL,0,0,0) || prctl(PR_SET_DUMPABLE,0,0,0,0) || prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)) return -2;
    struct sock_filter rules[]={
      BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,arch)),
      BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,A5_AUDIT_ARCH,1,0),
      BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_KILL_PROCESS),
      BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,nr)),
      READ_OPEN(openat,2),
#ifdef __NR_open
      READ_OPEN(open,1),
#endif
      /* Only the two inherited result/error pipes may receive write(). */
      BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,__NR_write,0,5),
      BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,args)),
      BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,1,2,0),
      BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,2,1,0),
      BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM),
      BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW),
      ACCEPT(read), ACCEPT(pread64), ACCEPT(close), ACCEPT(lseek), ACCEPT(fstat),
      ACCEPT(newfstatat), ACCEPT(readlinkat), ACCEPT(getdents64), ACCEPT(fcntl),
#ifdef __NR_stat
      ACCEPT(stat), ACCEPT(lstat), ACCEPT(readlink), ACCEPT(access),
#endif
#ifdef __NR_statx
      ACCEPT(statx),
#endif
      ACCEPT(faccessat), ACCEPT(mmap), ACCEPT(munmap), ACCEPT(mprotect),
      ACCEPT(brk), ACCEPT(madvise), ACCEPT(mremap), ACCEPT(futex),
      ACCEPT(rt_sigaction), ACCEPT(rt_sigprocmask), ACCEPT(rt_sigreturn), ACCEPT(sigaltstack),
      ACCEPT(getpid), ACCEPT(getppid), ACCEPT(gettid), ACCEPT(getuid), ACCEPT(geteuid),
      ACCEPT(getgid), ACCEPT(getegid), ACCEPT(clock_gettime), ACCEPT(gettimeofday),
      ACCEPT(nanosleep), ACCEPT(clock_nanosleep), ACCEPT(sched_yield), ACCEPT(getrandom),
      ACCEPT(uname), ACCEPT(getcwd), ACCEPT(exit), ACCEPT(exit_group),
#ifdef __NR_poll
      ACCEPT(poll), ACCEPT(select),
#endif
      ACCEPT(ppoll), ACCEPT(pselect6),
      BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM)
    };
    struct sock_fprog program={(unsigned short)(sizeof(rules)/sizeof(rules[0])),rules};
    return prctl(PR_SET_SECCOMP,SECCOMP_MODE_FILTER,&program,0,0)==0 ? 0 : -3;
}
#elif defined(__APPLE__)
#include <dlfcn.h>
#include <pthread.h>
#include <time.h>
static pid_t owner;
static void *watch_owner(void *unused) {
 (void)unused;struct timespec delay={0,100000000};
 while(getppid()==owner)nanosleep(&delay,NULL);
 _exit(0);return NULL;
}
int a5_capability_enter_policy(void) {
    void *lib=dlopen("/usr/lib/libsandbox.1.dylib",RTLD_NOW|RTLD_LOCAL);
    int (*init)(const char*,uint64_t,char**)=lib?dlsym(lib,"sandbox_init"):NULL;
    void (*release)(char*)=lib?dlsym(lib,"sandbox_free_error"):NULL;
    if (!init || !release) return -1;
    owner=getppid();pthread_t watcher;
    if(owner<=1 || pthread_create(&watcher,NULL,watch_owner,NULL))return -2;
    pthread_detach(watcher);
    char *error=NULL;
    int result=init("(version 1)(deny default)(allow file-read*)(allow sysctl-read)"
                    "(allow process-info*)(allow signal (target self))",0,&error);
    if (error) release(error);
    return result;
}
#else
int a5_capability_enter_policy(void) { return -1; }
#endif
