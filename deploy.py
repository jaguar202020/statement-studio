"""Production entry point for container hosting."""
import os
from waitress import serve
from webapp import application,MAX_BYTES

if __name__=='__main__':
    serve(application,host=os.environ.get('HOST','0.0.0.0'),port=int(os.environ.get('PORT','10000')),
          threads=2,connection_limit=30,channel_timeout=600,
          max_request_body_size=MAX_BYTES,inbuf_overflow=MAX_BYTES+1,
          outbuf_overflow=MAX_BYTES*4,expose_tracebacks=False)
