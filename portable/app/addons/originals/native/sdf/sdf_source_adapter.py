"""Python file adapter for indexed gzip with bounded compressed offsets."""
import io

class PythonOnlyFile:
    """No fdopen CRT allocation; this snapshot is explicitly below LONG_MAX."""
    mode='rb'
    def __init__(self,raw,max_size):
        if not 0 <= max_size < 2**31:raise RuntimeError('PythonIO compressed source must be below 2^31 bytes')
        self.raw=raw;self.max_size=max_size;self.max_position=0
    def fileno(self):raise io.UnsupportedOperation('Use pinned PythonIO, never native fdopen')
    def seekable(self):return True
    def readable(self):return True
    def writable(self):return False
    def read(self,n=-1):
        value=self.raw.read(n);self.tell();return value
    def tell(self):
        pos=self.raw.tell()
        if not 0<=pos<=self.max_size or pos>=2**31:raise RuntimeError('PythonIO compressed position exceeds pinned boundary')
        self.max_position=max(self.max_position,pos);return pos
    def seek(self,offset,whence=0):
        self.raw.seek(offset,whence);return self.tell()
