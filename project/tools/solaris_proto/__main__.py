"""python3 -m solaris_proto <hex>   (from project/tools): decode one frame and print it as JSON."""

import json
import sys

from .frame import decode

print(json.dumps(decode(bytes.fromhex(sys.argv[1])), indent=2))
