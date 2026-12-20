CC ?= cc
CFLAGS ?= -O2 -Wall -Wextra
PYTHON ?= python3

ifeq ($(OS),Windows_NT)
EXEEXT ?= .exe
endif
PACKER ?= tools/psvpack$(EXEEXT)

.PHONY: all test
all: $(PACKER)

$(PACKER): tools/psvpack.c
	$(CC) $(CPPFLAGS) $(CFLAGS) $(LDFLAGS) -o "$@" "$<" $(LDLIBS)

test:
	cd .. && $(PYTHON) -m unittest discover -s tests -v
