"""Start the single local backend for the same-origin web proxy."""

import uvicorn

if __name__ == "__main__":
    uvicorn.run("nightshift.api.app:app", host="127.0.0.1", port=8100, proxy_headers=False)
