/* Minimal setcap replacement (libcap-progs is not installed, libcap-devel is).
 * usage: mini_setcap <caps-text> <file>, e.g. mini_setcap cap_net_raw+eip /path/python3.13 */
#include <stdio.h>
#include <sys/capability.h>

int main(int argc, char** argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: %s <caps-text> <file>\n", argv[0]);
        return 1;
    }
    cap_t caps = cap_from_text(argv[1]);
    if (caps == NULL) {
        perror("cap_from_text");
        return 1;
    }
    if (cap_set_file(argv[2], caps) != 0) {
        perror("cap_set_file");
        cap_free(caps);
        return 1;
    }
    cap_free(caps);
    printf("applied '%s' to %s\n", argv[1], argv[2]);
    return 0;
}
