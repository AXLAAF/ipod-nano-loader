CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra
PKG_CFLAGS := $(shell pkg-config --cflags libgpod-1.0 glib-2.0)
PKG_LIBS := $(shell pkg-config --libs libgpod-1.0 glib-2.0)

.PHONY: all clean

all: sync_ipod

sync_ipod: sync_ipod.c
	$(CC) $(CFLAGS) -o $@ $< $(PKG_CFLAGS) $(PKG_LIBS)

clean:
	rm -f sync_ipod
