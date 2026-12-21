"""Run one Linux transfer worker with bounded memory, CPU and output."""

import os
import resource
import sys

resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
resource.setrlimit(resource.RLIMIT_CPU, (25, 30))
resource.setrlimit(resource.RLIMIT_FSIZE, (17 << 20, 17 << 20))
os.execv("/app/faro-web-ftp", ["faro-web-ftp", *sys.argv[1:]])
