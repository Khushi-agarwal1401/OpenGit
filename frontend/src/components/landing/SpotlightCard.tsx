"use client";

import { useEffect, useRef, type ReactNode } from "react";

interface SpotlightCardProps {
  id?: string;
  className?: string;
  children: ReactNode;
}

export function SpotlightCard({
  id,
  className = "",
  children,
}: SpotlightCardProps) {
  const cardRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const el = cardRef.current;
    if (!el) return;

    let rect = el.getBoundingClientRect();
    const resizeObserver = new ResizeObserver(() => {
      rect = el.getBoundingClientRect();
    });
    resizeObserver.observe(el);

    const handlePointerMove = (event: PointerEvent) => {
      if (rect.width === 0 || rect.height === 0) return;
      const x = ((event.clientX - rect.left) / rect.width) * 100;
      const y = ((event.clientY - rect.top) / rect.height) * 100;
      el.style.setProperty("--mouse-x", `${x}%`);
      el.style.setProperty("--mouse-y", `${y}%`);
    };

    el.addEventListener("pointermove", handlePointerMove);
    return () => {
      resizeObserver.disconnect();
      el.removeEventListener("pointermove", handlePointerMove);
    };
  }, []);

  return (
    <article
      id={id}
      ref={cardRef}
      className={`spotlight-card relative overflow-hidden rounded-2xl border border-border bg-card p-6 ${className}`}
    >
      <div className="spotlight-layer" aria-hidden="true" />
      <div className="relative z-10 flex h-full flex-col justify-between gap-6">
        {children}
      </div>
    </article>
  );
}
