import { type SVGProps, useId } from "react";

/** V1's own small set: panes of glass lit from the top left. They take the text colour. */
type IconProps = Omit<SVGProps<SVGSVGElement>, "children">;

function Glass({ draw, ...props }: IconProps & { draw: (paint: { pane: string; rim: string }) => React.ReactNode }) {
  // Ids stay unique when an icon appears more than once on a page.
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  return (
    <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
      <defs>
        <linearGradient id={`${id}p`} gradientUnits="userSpaceOnUse" x1="6" y1="3" x2="16" y2="21">
          <stop stopColor="currentColor" stopOpacity="0.62" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0.22" />
        </linearGradient>
        <linearGradient id={`${id}r`} gradientUnits="userSpaceOnUse" x1="4" y1="3" x2="20" y2="21">
          <stop stopColor="currentColor" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0.6" />
        </linearGradient>
      </defs>
      {draw({ pane: `url(#${id}p)`, rim: `url(#${id}r)` })}
    </svg>
  );
}

export function AddIcon(props: IconProps) {
  return (
    <Glass
      {...props}
      draw={({ pane, rim }) => (
        <path
          d="M10.5 4.9a1.5 1.5 0 0 1 3 0v5.6h5.6a1.5 1.5 0 0 1 0 3h-5.6v5.6a1.5 1.5 0 0 1-3 0v-5.6H4.9a1.5 1.5 0 0 1 0-3h5.6z"
          fill={pane}
          stroke={rim}
          strokeWidth="1.3"
        />
      )}
    />
  );
}

export function RecordIcon(props: IconProps) {
  return (
    <Glass
      {...props}
      draw={({ pane, rim }) => (
        <>
          <path d="M16.4 10.4l3.3-2.2c.8-.5 1.8 0 1.8 1v5.6c0 1-1 1.5-1.8 1l-3.3-2.2z" fill={rim} stroke={rim} strokeWidth="1.3" />
          <rect x="2.4" y="5.6" width="13.6" height="12.8" rx="4" fill={pane} stroke={rim} strokeWidth="1.3" />
          <circle cx="9.2" cy="12" r="2.3" fill="currentColor" className="transition-colors group-hover/record:text-[#ff6b6b]" />
        </>
      )}
    />
  );
}

export function KeyIcon(props: IconProps) {
  return (
    <Glass
      {...props}
      draw={({ pane, rim }) => (
        <>
          <path d="M11.6 12.4l8.2-8.2M17.2 6.8l2.6 2.6M14.2 9.8l2 2" stroke={rim} strokeWidth="2.1" />
          <circle cx="8.1" cy="15.9" r="5" fill={pane} stroke={rim} strokeWidth="1.3" />
          <circle cx="7.4" cy="16.6" r="1.5" fill="currentColor" />
        </>
      )}
    />
  );
}

/** The V1 mark. The browser tab icon in app/icon.svg is the same drawing. */
export function V1Mark(props: IconProps) {
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  return (
    <svg viewBox="0 0 32 32" fill="none" role="img" aria-label="V1" {...props}>
      <defs>
        <linearGradient id={`${id}f`} x1="0" y1="0" x2="0" y2="1">
          <stop stopColor="#6aa5ff" />
          <stop offset="1" stopColor="#2563eb" />
        </linearGradient>
        <linearGradient id={`${id}r`} x1="0" y1="0" x2="1" y2="1">
          <stop stopColor="#fff" stopOpacity="0.75" />
          <stop offset="0.5" stopColor="#fff" stopOpacity="0.12" />
          <stop offset="1" stopColor="#fff" stopOpacity="0.3" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill={`url(#${id}f)`} />
      <path d="M0 9a9 9 0 0 1 9-9h12L0 21z" fill="#fff" fillOpacity="0.13" />
      <rect x="0.6" y="0.6" width="30.8" height="30.8" rx="8.4" stroke={`url(#${id}r)`} strokeWidth="1.2" />
      <path d="M6.7 9.8l5.2 12.4 5.3-12.4M20.7 12.4l4.5-2.6v12.4" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
