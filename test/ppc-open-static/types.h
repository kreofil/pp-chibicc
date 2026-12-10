#ifndef PPC_OPEN_STATIC_TYPES_H
#define PPC_OPEN_STATIC_TYPES_H

typedef struct OpenColor { int id; } enum { red } OpenColor;
typedef struct OpenShape { int id; } case { void point; } OpenShape;
int color<OpenColor *x>(void) = 0;
int shape<OpenShape *x>(void) = 0;
int blue_index(void);
int green_index(void);
int box_index(void);
int circle_index(void);
OpenShape *box_ptr(void);
OpenShape *circle_ptr(void);
int check_payloads(void);

#endif
