import { useCallback, useEffect, useState } from "react";
import { useBackend, useHash } from "./bits";
import { Desk } from "./desk/Desk";
import { Locker } from "./locker/Locker";

export default function App() {
  const api = useBackend();
  const [route, go] = useHash();
  const [kept, setKept] = useState(0);
  const [lockByDefault, setLockByDefault] = useState(true);
  const count = useCallback(() => {
    api.list().then((rows) => setKept(rows.filter((r) => r.kind === "finding").length), () => undefined);
    api.settings().then((s) => setLockByDefault(s.preferences.timestamp_new), () => undefined);
  }, [api]);
  useEffect(count, [count]);
  const open = /^(locker(\/[0-9a-f]{32})?|settings)$/.test(route);
  return (
    <>
      {/* Pushes ink about, so that stamps look stamped. */}
      <svg width="0" height="0" className="defs" aria-hidden="true">
        <filter id="rough">
          <feTurbulence type="fractalNoise" baseFrequency=".07" numOctaves="3" result="n" />
          <feDisplacementMap in="SourceGraphic" in2="n" scale="2.4" />
        </filter>
      </svg>
      <Desk kept={kept} lockByDefault={lockByDefault} onKept={count} go={go} />
      {open && <Locker route={route} go={go} onChange={count} />}
    </>
  );
}
