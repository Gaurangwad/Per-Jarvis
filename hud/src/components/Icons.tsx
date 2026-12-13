/** Small stroke icons, 16px grid, currentColor. */
import type { SVGProps } from "react";

const base: SVGProps<SVGSVGElement> = {
  width: 16,
  height: 16,
  viewBox: "0 0 16 16",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
};

export const MicIcon = () => (
  <svg {...base}>
    <rect x="5.5" y="1.75" width="5" height="8" rx="2.5" />
    <path d="M3 7.5a5 5 0 0 0 10 0M8 12.5v2" />
  </svg>
);

export const ArrowUpIcon = () => (
  <svg {...base} strokeWidth={1.75}>
    <path d="M8 13V3.5M4 7.25 8 3.25l4 4" />
  </svg>
);

export const StopIcon = () => (
  <svg {...base}>
    <rect x="4" y="4" width="8" height="8" rx="1.5" fill="currentColor" stroke="none" />
  </svg>
);

export const GearIcon = () => (
  <svg {...base}>
    <circle cx="8" cy="8" r="2" />
    <path d="M8 1.75v1.5M8 12.75v1.5M14.25 8h-1.5M3.25 8h-1.5M12.42 3.58l-1.06 1.06M4.64 11.36l-1.06 1.06M12.42 12.42l-1.06-1.06M4.64 4.64 3.58 3.58" />
  </svg>
);

export const CalendarIcon = () => (
  <svg {...base}>
    <rect x="2" y="3" width="12" height="11" rx="2" />
    <path d="M2 6.5h12M5.25 1.75v2.5M10.75 1.75v2.5" />
  </svg>
);

export const MailIcon = () => (
  <svg {...base}>
    <rect x="1.75" y="3" width="12.5" height="10" rx="2" />
    <path d="m2.5 4 5.5 4.25L13.5 4" />
  </svg>
);

export const SunIcon = () => (
  <svg {...base}>
    <circle cx="8" cy="8" r="3" />
    <path d="M8 1.5v1.25M8 13.25v1.25M14.5 8h-1.25M2.75 8H1.5M12.6 3.4l-.9.9M4.3 11.7l-.9.9M12.6 12.6l-.9-.9M4.3 4.3l-.9-.9" />
  </svg>
);

export const LinkIcon = () => (
  <svg {...base}>
    <path d="M6.5 9.5 9.5 6.5M7 4.5l1-1a2.83 2.83 0 0 1 4 4l-1 1M9 11.5l-1 1a2.83 2.83 0 0 1-4-4l1-1" />
  </svg>
);

export const VideoIcon = () => (
  <svg {...base}>
    <rect x="1.75" y="4" width="9" height="8" rx="1.75" />
    <path d="m10.75 7 3.5-2v6l-3.5-2" />
  </svg>
);

export const KeyIcon = () => (
  <svg {...base}>
    <circle cx="5" cy="10.5" r="2.75" />
    <path d="m7 8.5 6-6M11 4.5l1.5 1.5" />
  </svg>
);

/** The booking check: the ring draws, then the tick draws as it closes (cause, then effect). */
export const DrawnCheck = () => (
  <svg className="drawn-check" width="28" height="28" viewBox="0 0 28 28" fill="none" aria-hidden>
    <circle className="ring" cx="14" cy="14" r="12" pathLength={1} />
    <path className="tick" d="M8.75 14.5 12.5 18l7-8" pathLength={1} />
  </svg>
);

/** A processor chip: the laptop check (heat and hog watch). */
export const ChipIcon = () => (
  <svg {...base}>
    <rect x="4" y="4" width="8" height="8" rx="1.5" />
    <path d="M6 1.75v2.25M10 1.75v2.25M6 12v2.25M10 12v2.25M1.75 6h2.25M1.75 10h2.25M12 6h2.25M12 10h2.25" />
  </svg>
);
