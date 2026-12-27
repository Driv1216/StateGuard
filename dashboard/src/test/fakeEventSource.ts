/** Stands in for the browser's EventSource, which jsdom does not provide. */
export class FakeEventSource extends EventTarget {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  static instances: FakeEventSource[] = [];

  readyState = FakeEventSource.OPEN;

  constructor(public readonly url: string) {
    super();
    FakeEventSource.instances.push(this);
  }

  send(event: object) {
    this.dispatchEvent(new MessageEvent("job", { data: JSON.stringify(event) }));
  }

  fail(readyState: number) {
    this.readyState = readyState;
    this.dispatchEvent(new Event("error"));
  }

  close() {
    this.readyState = FakeEventSource.CLOSED;
  }
}
