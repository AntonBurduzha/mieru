import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useState,
} from 'react';
import { createPortal } from 'react-dom';

type SlotName = 'header-start' | 'header-end' | 'footer-end';

interface ShellSlots {
  targets: Record<SlotName, HTMLElement | null>;
  register: (name: SlotName, element: HTMLElement | null) => void;
  /** How many mounted ShellSlots fill each target. */
  filled: Record<SlotName, number>;
  fill: (name: SlotName, by: 1 | -1) => void;
}

const ShellSlotsContext = createContext<ShellSlots | null>(null);

/** Holds the shell's targets, so a page can put its own controls into the header and footer. */
export function ShellSlotsProvider({ children }: { children: ReactNode }) {
  const [targets, setTargets] = useState<ShellSlots['targets']>({
    'header-start': null,
    'header-end': null,
    'footer-end': null,
  });
  const register = useCallback((name: SlotName, element: HTMLElement | null) => {
    setTargets((prev) => (prev[name] === element ? prev : { ...prev, [name]: element }));
  }, []);
  const [filled, setFilled] = useState<ShellSlots['filled']>({
    'header-start': 0,
    'header-end': 0,
    'footer-end': 0,
  });
  const fill = useCallback((name: SlotName, by: 1 | -1) => {
    setFilled((prev) => ({ ...prev, [name]: prev[name] + by }));
  }, []);
  const value = useMemo(
    () => ({ targets, register, filled, fill }),
    [targets, register, filled, fill],
  );
  return <ShellSlotsContext value={value}>{children}</ShellSlotsContext>;
}

/** Where a slot's content lands; with no provider, an empty element. */
export function ShellSlotTarget({ name, className }: { name: SlotName; className?: string }) {
  const register = useContext(ShellSlotsContext)?.register;
  const ref = useCallback(
    (element: HTMLDivElement | null) => {
      register?.(name, element);
    },
    [register, name],
  );
  return <div ref={ref} className={className} />;
}

/** Portals its children into the shell's target; renders them in place when no shell is mounted. */
export function ShellSlot({ name, children }: { name: SlotName; children: ReactNode }) {
  const slots = useContext(ShellSlotsContext);
  const fill = slots?.fill;
  // Before paint, so the shell never shows what the page's content replaces
  useLayoutEffect(() => {
    if (fill === undefined) return;
    fill(name, 1);
    return () => {
      fill(name, -1);
    };
  }, [fill, name]);
  if (slots === null) return children;
  const target = slots.targets[name];
  return target === null ? null : createPortal(children, target);
}

/**
 * Whether a page has mounted a ShellSlot for this name, so the shell can leave out what it
 * replaces. It counts mounted slots, not their content: an empty ShellSlot still counts.
 */
export function useShellSlotFilled(name: SlotName): boolean {
  return (useContext(ShellSlotsContext)?.filled[name] ?? 0) > 0;
}
