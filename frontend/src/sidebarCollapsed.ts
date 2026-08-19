import { useCallback, useState } from "react";

const STORAGE_KEY = "kicker-webtool-sidebar-collapsed";

function read(): boolean {
  return localStorage.getItem(STORAGE_KEY) === "1";
}

export function useSidebarCollapsed() {
  const [collapsed, setCollapsedState] = useState<boolean>(read);

  const setCollapsed = useCallback((value: boolean) => {
    localStorage.setItem(STORAGE_KEY, value ? "1" : "0");
    setCollapsedState(value);
  }, []);

  const toggle = useCallback(() => setCollapsed(!read()), [setCollapsed]);

  return { collapsed, setCollapsed, toggle };
}
