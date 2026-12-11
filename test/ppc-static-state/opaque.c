struct StateChoice;
int state_get<struct StateChoice *x>(void);

int opaque_size(void) { return get_spec_size(struct StateChoice); }
void *opaque_ptr(int index) { return get_spec_ptr(struct StateChoice, index); }
