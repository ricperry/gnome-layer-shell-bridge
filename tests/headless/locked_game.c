#include <SDL2/SDL.h>
#include <stdio.h>
int main(void) {
  if (SDL_Init(SDL_INIT_VIDEO) < 0) return 1;
  SDL_Window *win = SDL_CreateWindow("Pointer lock fixture", 0, 0, 800, 600, SDL_WINDOW_FULLSCREEN_DESKTOP);
  if (!win) return 1;
  SDL_Surface *surface = SDL_GetWindowSurface(win);
  if (!surface) return 1;
  SDL_FillRect(surface, NULL, SDL_MapRGB(surface->format, 30, 50, 70));
  SDL_UpdateWindowSurface(win);
  if (SDL_SetRelativeMouseMode(SDL_TRUE) < 0) return 1;
  SDL_StopTextInput();
  SDL_Event ev;
  while (SDL_WaitEvent(&ev)) {
    if (ev.type == SDL_QUIT) break;
    if (ev.type == SDL_KEYDOWN || ev.type == SDL_KEYUP) {
      fprintf(stderr, "GAME KEY %c %s\n", ev.type == SDL_KEYDOWN ? '+' : '-', SDL_GetKeyName(ev.key.keysym.sym));
      fflush(stderr);
    }
  }
  SDL_Quit(); return 0;
}
