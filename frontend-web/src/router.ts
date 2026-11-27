import { useEffect, useState } from "react";

export type Route = { page: string; param: string };

export function parseHash(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const [page, ...rest] = raw.split("/");
  return { page: page || "overview", param: rest.map(decodeURIComponent).join("/") };
}

export function useHashRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
  useEffect(() => {
    const listener = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", listener);
    return () => window.removeEventListener("hashchange", listener);
  }, []);
  return route;
}

export function navigate(page: string, param?: string) {
  window.location.hash = param ? `${page}/${encodeURIComponent(param)}` : page;
}
