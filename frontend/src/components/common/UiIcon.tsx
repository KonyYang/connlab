import type { ReactElement } from "react";

export type UiIconName =
  | "pause" | "stop"
  | "undo" | "eye" | "eye-off" | "column-width" | "insert"
  | "image" | "calendar" | "grip" | "more" | "layout" | "close" | "plus"
  | "arrow-up" | "arrow-down" | "arrow-right" | "chart-rise" | "chart-fall" | "chart-stages"
  | "archive"
  | "arrow-left"
  | "bell"
  | "chevron-down"
  | "clock"
  | "cloud-sync"
  | "columns"
  | "dashboard"
  | "download"
  | "copy"
  | "edit"
  | "file"
  | "filter"
  | "folder-clock" | "network" | "sheet" | "gauge" | "diagnostics" | "check" | "warning"
  | "folder"
  | "folder-move"
  | "grid"
  | "help"
  | "hourglass"
  | "lock"
  | "list"
  | "new-project"
  | "package"
  | "project-overview"
  | "projects"
  | "refresh"
  | "save"
  | "file-export"
  | "search"
  | "settings"
  | "sort-ascending"
  | "sort-descending"
  | "trash"
  | "user"
  | "reports"
  | "templates"
  | "tools"
  | "library"
  | "outlook"
  | "tray-import" | "tray-export"
  | "upload"
  | "workbench"
  | "yuan";

type UiIconProps = {
  name: UiIconName;
};

const TRAY = <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />;

const PATHS: Record<UiIconName, ReactElement> = {
  pause: <path d="M8 5v14M16 5v14" strokeWidth="3.5"/>,
  stop: <rect x="5" y="5" width="14" height="14" rx="1.5" fill="currentColor"/>,
  undo: <path d="M9 5 3 11l6 6M3 11h11a6 6 0 0 1 6 6v2" />,
  eye: <><path d="M2 12c2.7-4 6-6 10-6s7.3 2 10 6c-2.7 4-6 6-10 6s-7.3-2-10-6Z" /><circle cx="12" cy="12" r="2.5" /></>,
  "eye-off": <path d="M3 3l18 18M9 5.5A12 12 0 0 1 22 12a16 16 0 0 1-3 4M6 6.5A14 14 0 0 0 2 12c4 7 10 8.5 15 5.5M10 10a3 3 0 0 0 4 4" />,
  "column-width": <path d="M3 5v14M21 5v14M6 12h12m-9-3-3 3 3 3m6-6 3 3-3 3" />,
  insert: <><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M12 9v6M9 12h6"/></>,
  image: <><rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="8.5" cy="8.5" r="1.7" /><path d="m4 19 6-6 2 2 4-5 5 6"/></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M7 3v4m10-4v4M3 10h18" /></>,
  grip: <path strokeWidth="3" d="M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01" />,
  more: <path strokeWidth="3" d="M5 12h.01M12 12h.01M19 12h.01" />,
  layout: <path d="M8 3h8v7H8zM2 14h8v7H2zm12 0h8v7h-8z" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  plus: <path d="M5 12h14M12 5v14" />,
  "arrow-up": <path d="M12 20V4m-7 7 7-7 7 7" />,
  "arrow-down": <path d="M12 4v16m-7-7 7 7 7-7" />,
  "arrow-right": <path d="M4 12h16m-7-7 7 7-7 7" />,
  "chart-rise": <path d="M3 3v18h18M6 18C12 17.8 16 12.8 18.5 4M6 18C13 18 18 16 21 10" />,
  "chart-fall": <path d="M3 3v18h18M6 5C15 6 19 11 21 19M6 11C15 12 19 15 21 19" />,
  "chart-stages": (
    <>
      <path d="M3 3v18h18M6 17h7v-5h7V7" />
      <g fill="currentColor" stroke="none">
        <circle cx="6" cy="17" r="1.7" />
        <circle cx="13" cy="12" r="1.7" />
        <circle cx="20" cy="7" r="1.7" />
      </g>
    </>
  ),
  save: <path d="M5 3h11l5 5v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm2 0v6h9V3M7 21v-8h10v8" />,
  "file-export": <path d="M12 21H5V3h9l5 5v3m-5-8v6h5m-7 7h10m-4-4 4 4-4 4" />,
  "arrow-left": <path d="M20 12H4m7-7-7 7 7 7" />,
  archive: (
    <>
      <path d="M4 8h16v12H4z" />
      <path d="M3 4h18v4H3z" />
      <path d="M9 13h6" />
    </>
  ),
  bell: (
    <>
      <path d="M6 8a6 6 0 1 1 12 0c0 7 3 7 3 9H3c0-2 3-2 3-9" />
      <path d="M10 21h4" />
    </>
  ),
  "chevron-down": <path d="m6 9 6 6 6-6" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  "cloud-sync": (
    <>
      <path d="M17 18h1.5a3.5 3.5 0 0 0 0-7 5.5 5.5 0 0 0-10.4-2A4.5 4.5 0 0 0 6.5 18H7" />
      <path d="M10 15a3 3 0 0 1 5-2.2l1 1" />
      <path d="M16 11v3h-3" />
      <path d="M14 18a3 3 0 0 1-5 2.2l-1-1" />
      <path d="M8 22v-3h3" />
    </>
  ),
  columns: (
    <>
      <path d="M4 5h16v14H4z" />
      <path d="M10 5v14M14 5v14" />
    </>
  ),
  dashboard: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <rect x="14" y="14" width="7" height="7" rx="1" />
    </>
  ),
  download: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v9" />
      <path d="m8.5 12.5 3.5 3.5 3.5-3.5" />
    </>
  ),
  copy: (
    <>
      <path d="M8 8h10v12H8z" />
      <path d="M6 16H4V4h10v2" />
    </>
  ),
  edit: (
    <>
      <path d="M4 20h4l11-11a2.8 2.8 0 0 0-4-4L4 16z" />
      <path d="M13.5 6.5l4 4" />
    </>
  ),
  filter: <path d="M4 5h16l-6 7v5l-4 2v-7z" />,
  file: (
    <>
      <path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" />
      <path d="M14 3v6h6" />
      <path d="M8 13h8M8 17h5" />
    </>
  ),
  "folder-clock": <path d="M3 18V6a2 2 0 012-2h5l2 3h8a1 1 0 011 1v3M3 18a2 2 0 002 2h5M3 10h10M22 17a5 5 0 11-10 0 5 5 0 0110 0M17 14v3l2 1" />,
  "network": <path d="M4 3h16v7H4zM7 6.5h1M12 10v5M3 17h6v4H3zM15 17h6v4h-6zM6 17v-3h12v3" />,
  "sheet": <path d="M5 3h10l4 4v14H5zM14 3v5h5M8 11h8v7H8zM12 11v7M8 14.5h8" />,
  "gauge": <path d="M4 19a10 10 0 1116 0H4zM12 15l5-6M5 13h1M8 8l1 1M12 6v1M18 13h1M13 15a1 1 0 11-2 0 1 1 0 012 0" />,
  "diagnostics": <path d="M5 3h10l4 4v14H5zM14 3v5h5M2 14h6l2-4 3 7 2-3h7" />,
  "check": <path d="M4 12l5 5L20 6" />,
  "warning": <path d="M11 4a1.2 1.2 0 012 0l9 15a1 1 0 01-1 1H3a1 1 0 01-1-1zM12 9v5m0 3v.1" />,
  folder: (
    <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
  ),
  workbench: (
    <>
      <path d="M3 8v9a2 2 0 0 0 2 2h8" />
      <path d="M3 8a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v2" />
      <path d="M17.5 13.8v1M17.5 20.2v1M14.3 17.5h-1M21.7 17.5h-1M15.2 15.2l-.7-.7M20.5 20.5l-.7-.7M19.8 15.2l.7-.7M15.2 19.8l.7.7" />
      <circle cx="17.9" cy="17.5" r="2.4" />
    </>
  ),
  "folder-move": (
    <>
      <path d="M3 7v10a2 2 0 0 0 2 2h8" />
      <path d="M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v4" />
      <path d="M14 17h7" />
      <path d="m18 14 3 3-3 3" />
    </>
  ),
  grid: (
    <>
      <path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z" />
    </>
  ),
  help: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M9.8 9a2.3 2.3 0 0 1 4.4 1c0 2-2.2 2.2-2.2 4" />
      <path d="M12 17h.01" />
    </>
  ),
  hourglass: (
    <g className="cl-hourglass" strokeWidth="1.5">
      <path d="M5.5 3.5h13m-13 17h13M7 3.5v2.3c0 2.3 1.2 3.5 3.2 5.1a1.4 1.4 0 0 1 0 2.2C8.2 14.7 7 15.9 7 18.2v2.3m10-17v2.3c0 2.3-1.2 3.5-3.2 5.1a1.4 1.4 0 0 0 0 2.2c2 1.6 3.2 2.8 3.2 5.1v2.3" />
      <g className="cl-hourglass-sand" fill="currentColor" stroke="none">
        <path className="cl-hourglass-upper" d="M8.8 6.3h6.4c-.2 1-1.3 2.2-3.2 3.5-1.9-1.3-3-2.5-3.2-3.5Z" />
        <circle className="cl-hourglass-grain" cx="12" cy="14.3" r=".85" />
        <path className="cl-hourglass-lower" d="M8.8 18.7c.3-.9 1.3-1.6 3.2-2.8 1.9 1.2 2.9 1.9 3.2 2.8Z" />
      </g>
    </g>
  ),
  lock: (
    <>
      <rect x="5" y="10" width="14" height="11" rx="2" />
      <path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3" />
    </>
  ),
  yuan: <path d="m5 4 7 8 7-8M12 12v8M6.5 12h11m-11 4h11" />,
  list: (
    <>
      <path d="M8 6h13M8 12h13M8 18h13" />
      <path d="M3 6h.01M3 12h.01M3 18h.01" />
    </>
  ),
  "new-project": (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8v8M8 12h8" />
    </>
  ),
  package: (
    <>
      <path d="m12 3 8 4.5v9L12 21l-8-4.5v-9z" />
      <path d="M4 7.5 12 12l8-4.5M12 12v9" />
    </>
  ),
  "project-overview": (
    <>
      <rect x="4" y="5" width="16" height="14" rx="2" />
      <path d="M4 9h16" />
      <path d="M9 5v14" />
      <path d="M12 12h5" />
      <path d="M12 16h5" />
      <path d="M6.5 12h.01" />
      <path d="M6.5 16h.01" />
    </>
  ),
  projects: (
    <>
      <path d="M3 7v10a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-6l-2-2H5a2 2 0 0 0-2 2z" />
    </>
  ),
  refresh: (
    <>
      <path d="M20 6v5h-5" />
      <path d="M4 18v-5h5" />
      <path d="M18 11a6 6 0 0 0-10-4l-4 4" />
      <path d="M6 13a6 6 0 0 0 10 4l4-4" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="7" />
      <path d="m16 16 4 4" />
    </>
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </>
  ),
  "sort-ascending": (
    <>
      <path d="M7 17V5" />
      <path d="M4 8l3-3 3 3" />
      <path d="M13 8h3" />
      <path d="M13 12h5" />
      <path d="M13 16h7" />
    </>
  ),
  "sort-descending": (
    <>
      <path d="M7 7v12" />
      <path d="M4 16l3 3 3-3" />
      <path d="M13 8h7" />
      <path d="M13 12h5" />
      <path d="M13 16h3" />
    </>
  ),
  reports: (
    <>
      <path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" />
      <rect x="9" y="3" width="6" height="4" rx="1" />
      <path d="M9 14l2 2 4-4" />
    </>
  ),
  templates: (
    <>
      <rect x="3" y="3" width="7" height="7" />
      <rect x="14" y="3" width="7" height="7" />
      <rect x="3" y="14" width="7" height="7" />
      <rect x="14" y="14" width="7" height="7" />
    </>
  ),
  tools: (
    <path d="M14 6l4-4a6 6 0 0 0-7.3 7.3l-7.8 7.8a2.8 2.8 0 0 0 4 4l7.8-7.8A6 6 0 0 0 22 6l-4 4z" />
  ),
  library: (
    <>
      <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" />
      <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" />
    </>
  ),
  outlook: (
    <>
      <rect x="2" y="4" width="20" height="16" rx="2" />
      <path d="m22 7-10 6L2 7" />
    </>
  ),
  "tray-import": (
    <>
      <path d="M3 5H7.5A4.5 4.5 0 0 1 12 9.5V16m-4-4 4 4 4-4" />
      {TRAY}
    </>
  ),
  "tray-export": (
    <>
      <path d="M12 16V11.5A4.5 4.5 0 0 1 16.5 7H21m-4-4 4 4-4 4" />
      {TRAY}
    </>
  ),
  upload: (
    <>
      <path d="M12 16V4" />
      <path d="M8 8l4-4 4 4" />
      {TRAY}
    </>
  ),
  trash: (
    <>
      <path d="M5 7h14" />
      <path d="M10 11v6M14 11v6" />
      <path d="M6 7l1 13h10l1-13" />
      <path d="M9 7V4h6v3" />
    </>
  ),
  user: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M5 21a7 7 0 0 1 14 0" />
    </>
  )
};

export function UiIcon({ name }: UiIconProps): ReactElement {
  return (
    <svg
      aria-hidden="true"
      className="ui-icon"
      fill="none"
      focusable="false"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.8"
      viewBox="0 0 24 24"
    >
      {PATHS[name]}
    </svg>
  );
}
