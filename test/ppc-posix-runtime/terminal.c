#include <stdio.h>
#include <stdlib.h>
#include <sys/select.h>
#include <termios.h>
#include <unistd.h>

typedef struct TerminalEvent {} enum { key } const TerminalEvent;
int terminal_check<TerminalEvent *event>(int ready) { return ready; }
int terminal_check<TerminalEvent.key *event>(int ready) { return ready+1; }

int main(void) {
  struct termios original;
  if (tcgetattr(STDIN_FILENO, &original) != 0) return 1;
  struct termios raw = original;
  raw.c_lflag &= ~(ICANON | ECHO);
  raw.c_cc[VMIN] = 0;
  raw.c_cc[VTIME] = 0;
  if (tcsetattr(STDIN_FILENO, TCSANOW, &raw) != 0) return 2;

  fd_set input;
  FD_ZERO(&input);
  FD_SET(STDIN_FILENO, &input);
  struct timeval timeout = {2, 0};
  int count = select(STDIN_FILENO+1, &input, 0, 0, &timeout);
  char key = 0;
  int ready = count == 1 && FD_ISSET(STDIN_FILENO, &input) &&
              read(STDIN_FILENO, &key, 1) == 1 && key == 'q';
  int restored = tcsetattr(STDIN_FILENO, TCSANOW, &original) == 0;
  if (!ready || !restored || !system(0)) return 3;
  TerminalEvent.key event;
  if (terminal_check<&event>(ready) != 2) return 4;
  puts("POSIX terminal runtime OK");
  return 0;
}
