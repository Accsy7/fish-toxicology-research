/** One mounted network owns its requests, listeners, timers and object URLs. */
export class NetworkLifetime {
  constructor({fetchImpl = (...args) => globalThis.fetch(...args), onError = () => {}} = {}) {
    this.controller = new AbortController();
    this.fetchImpl = fetchImpl;
    this.onError = onError;
    this.cleanups = new Set();
    this.timers = new Set();
    this.urls = new Set();
  }
  get disposed() { return this.controller.signal.aborted; }
  assertActive() { this.controller.signal.throwIfAborted(); }
  signal(other) { return other ? AbortSignal.any([this.controller.signal, other]) : this.controller.signal; }
  async fetch(url, options = {}) {
    this.assertActive();
    const response = await this.fetchImpl(url, {...options, signal: this.signal(options.signal)});
    this.assertActive();
    return response;
  }
  listen(target, event, callback, options = {}) {
    const handler = value => {
      if (this.disposed) return;
      try {
        Promise.resolve(callback(value)).catch(error => {
          if (!this.disposed && error?.name !== 'AbortError') this.onError(error);
        });
      } catch (error) {
        if (!this.disposed && error?.name !== 'AbortError') this.onError(error);
      }
    };
    target.addEventListener(event, handler, {...options, signal: this.controller.signal});
  }
  timeout(callback, delay) {
    const id = setTimeout(() => {
      this.timers.delete(id);
      if (!this.disposed) callback();
    }, delay);
    this.timers.add(id);
    return id;
  }
  objectURL(blob) {
    const url = URL.createObjectURL(blob);
    this.urls.add(url);
    return url;
  }
  revokeURL(url) { URL.revokeObjectURL(url); this.urls.delete(url); }
  cleanup(callback) { this.cleanups.add(callback); return callback; }
  dispose() {
    if (this.disposed) return;
    this.controller.abort(new DOMException('Network view was closed.', 'AbortError'));
    for (const id of this.timers) clearTimeout(id);
    this.timers.clear();
    for (const callback of this.cleanups) callback();
    this.cleanups.clear();
    for (const url of this.urls) URL.revokeObjectURL(url);
    this.urls.clear();
  }
}
