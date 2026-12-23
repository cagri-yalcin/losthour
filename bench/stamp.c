/* The job: writes its name and the time of the shared clock. */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv) {
    long now;
    char line[128];
    if (argc != 4) return 2; /* CLOCK LOG NAME */
    int clock = open(argv[1], O_RDONLY), log = open(argv[2], O_WRONLY | O_APPEND);
    if (clock < 0 || log < 0 || read(clock, &now, sizeof now) != sizeof now) return 1;
    int n = snprintf(line, sizeof line, "%s %ld\n", argv[3], now);
    return write(log, line, n) == n ? 0 : 1;
}
