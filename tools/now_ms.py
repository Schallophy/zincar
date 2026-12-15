#!/usr/bin/env python3
# The current time in whole milliseconds since the UTC epoch.
#
# `date +%s%N` is not portable: GNU date has nanoseconds, BSD/macOS prints %N literally
# and the arithmetic then fails. This is host time, not compiler logic, so it lives in
# Python like the rest of the bootstrap boundary.

import time

print(time.time_ns() // 1000000)