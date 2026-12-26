/** Interface kit in the shadcn/ui manner: Radix behaviour, Tailwind styling, code owned by this repository. */
import { cva, type VariantProps } from "class-variance-authority";
import clsx, { type ClassValue } from "clsx";
import { AlertTriangle, Check, ChevronDown, Info, Loader2, WifiOff, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { AlertDialog, Dialog as D, DropdownMenu, Tabs as T, Tooltip as Tip } from "radix-ui";
import { type ButtonHTMLAttributes, type ReactNode, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { twMerge } from "tailwind-merge";
import { ApiError, NetworkError } from "@/lib/api";
import { words } from "@/lib/i18n";

export const cn = (...c: ClassValue[]) => twMerge(clsx(c));

const button = cva("btn inline-flex shrink-0 items-center justify-center gap-2 rounded-[3px] border font-medium whitespace-nowrap transition-colors disabled:opacity-55 [&_svg]:size-4 [&_svg]:shrink-0", {
  variants: {
    kind: {
      primary: "border-blue bg-blue text-white hover:bg-blue-2 hover:border-blue-2",
      plain: "border-rule bg-sheet text-ink hover:bg-hover hover:border-soft",
      quiet: "border-transparent bg-transparent text-ink hover:bg-black/6",
      danger: "border-bad bg-sheet text-bad hover:bg-bad-bg",
      positive: "border-good bg-good text-white hover:brightness-110",
    },
    size: { md: "min-h-9 px-3.5", sm: "min-h-8 px-2.5 text-[13px]", icon: "size-9 px-0" },
  },
  defaultVariants: { kind: "plain", size: "md" },
});
export function Button({ kind, size, busy, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof button> & { busy?: boolean }) {
  return (
    <button type="button" {...rest} disabled={rest.disabled || busy} aria-busy={busy || undefined} className={cn(button({ kind, size }), className)}>
      {busy && <Loader2 className="animate-spin" aria-hidden />}{children}
    </button>
  );
}
export const buttonClass = button;

export function IconButton({ label, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return <Hint text={label}><Button kind="quiet" size="icon" aria-label={label} {...rest}>{children}</Button></Hint>;
}
export function Hint({ text, children }: { text: ReactNode; children: ReactNode }) {
  return (
    <Tip.Root><Tip.Trigger asChild>{children}</Tip.Trigger>
      <Tip.Portal><Tip.Content sideOffset={5} className="z-[60] max-w-72 rounded-[3px] bg-ink px-2.5 py-1.5 text-[13px] text-white">{text}<Tip.Arrow className="fill-ink" /></Tip.Content></Tip.Portal>
    </Tip.Root>
  );
}

export function Field({ label, error, hint, required, children, className }: {
  label: ReactNode; error?: string; hint?: ReactNode; required?: boolean; className?: string;
  children: (p: { id: string; "aria-required"?: true; "aria-invalid"?: true; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  return (
    <div className={cn("min-w-0", className)}>
      <label htmlFor={id} className="mb-1 block text-[13px] font-medium">{label}{required && <span className="text-bad" aria-hidden> *</span>}</label>
      {children({ id, ...(required ? { "aria-required": true as const } : {}), ...(error ? { "aria-invalid": true as const } : {}), ...(error || hint ? { "aria-describedby": `${id}-m` } : {}) })}
      {(error || hint) && <p id={`${id}-m`} className={cn("mt-1 text-[13px]", error ? "text-bad" : "text-soft")}>{error ?? hint}</p>}
    </div>
  );
}
export function Select({ options, empty, ...rest }: React.SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[]; empty?: string }) {
  return (
    <span className={cn("relative block", rest.className)}>
      <select {...rest} className="field appearance-none pe-8">
        {empty !== undefined && <option value="">{empty}</option>}
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <ChevronDown className="pointer-events-none absolute end-2.5 top-1/2 size-4 -translate-y-1/2 text-soft" aria-hidden />
    </span>
  );
}

const GOOD = "active approved completed done passed paid delivered received posted verified met accepted controlled available settled resolved answered awarded on_track matched approved_as_noted closed applied sent issued";
const BAD = "rejected failed blocked overdue critical missed terminated suspended void occurred cancelled expired over_invoiced conflict";
const WARN = "submitted reported in_review under_review on_hold revise_and_resubmit reviewed high open investigating pending awaiting major mitigating fixed notified";
export const toneOf = (s: string) => (GOOD.split(" ").includes(s) ? "good" : BAD.split(" ").includes(s) ? "bad" : WARN.split(" ").includes(s) ? "warn" : "flat");
export function Status({ value }: { value: string | null | undefined }) {
  const { t } = useTranslation();
  if (!value) return <>–</>;
  const tone = toneOf(value);
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-[2px] px-1.5 py-0.5 text-[13px] leading-5 whitespace-nowrap",
      { good: "bg-good-bg text-good", bad: "bg-bad-bg text-bad", warn: "bg-warn-bg text-warn", flat: "bg-ground text-ink" }[tone])}>
      <span aria-hidden className={cn("size-1.5", tone === "bad" ? "rotate-45" : tone === "flat" ? "border border-current" : "rounded-full", tone !== "flat" && "bg-current")} />
      {t(words(value))}
    </span>
  );
}

export function Dialog({ open, onClose, title, description, children, footer, wide }: {
  open: boolean; onClose: () => void; title: ReactNode; description?: ReactNode; children?: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <D.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <AnimatePresence>
        {open && (
          <D.Portal forceMount>
            <D.Overlay asChild><motion.div className="fixed inset-0 z-40 bg-ink/45" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }} /></D.Overlay>
            <D.Content asChild {...(description ? {} : { "aria-describedby": undefined })}>
              <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 8 }} transition={{ duration: 0.18, ease: "easeOut" }}
                className={cn("fixed inset-x-0 bottom-0 z-50 mx-auto flex max-h-[92dvh] w-full flex-col rounded-t-md bg-sheet shadow-2xl sm:inset-y-0 sm:my-auto sm:h-fit sm:max-h-[88dvh] sm:rounded-[3px]", wide ? "sm:max-w-3xl" : "sm:max-w-lg")}>
                <div className="flex items-start gap-3 border-b px-5 py-3.5">
                  <div className="min-w-0 flex-1"><D.Title className="text-lg leading-6">{title}</D.Title>{description && <D.Description className="mt-1 text-soft">{description}</D.Description>}</div>
                  <D.Close asChild><Button kind="quiet" size="icon" className="-me-2 -mt-1.5" aria-label={t("Close")}><X /></Button></D.Close>
                </div>
                {children && <div className="min-h-0 overflow-y-auto px-5 py-4">{children}</div>}
                {footer && <div className="flex flex-wrap justify-end gap-2 border-t px-5 py-3">{footer}</div>}
              </motion.div>
            </D.Content>
          </D.Portal>
        )}
      </AnimatePresence>
    </D.Root>
  );
}
/** Side panel for one record. On phones it covers the screen. */
export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const { i18n } = useTranslation();
  const from = i18n.dir() === "rtl" ? -40 : 40;
  return (
    <D.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <AnimatePresence>
        {open && (
          <D.Portal forceMount>
            <D.Overlay asChild><motion.div className="fixed inset-0 z-30 bg-ink/35" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }} /></D.Overlay>
            <D.Content asChild aria-describedby={undefined}>
              <motion.div initial={{ opacity: 0, x: from }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: from }} transition={{ duration: 0.2, ease: "easeOut" }}
                className="fixed inset-y-0 end-0 z-30 flex w-full max-w-3xl flex-col bg-sheet shadow-2xl">
                <D.Title className="sr-only">{title}</D.Title>{children}
              </motion.div>
            </D.Content>
          </D.Portal>
        )}
      </AnimatePresence>
    </D.Root>
  );
}
export function Confirm({ open, title, body, action, danger, onConfirm, onClose }: {
  open: boolean; title: string; body: ReactNode; action: string; danger?: boolean; onConfirm: () => void; onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <AlertDialog.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 z-[55] bg-ink/45" />
        <AlertDialog.Content className="fixed inset-x-4 top-1/2 z-[56] mx-auto max-w-md -translate-y-1/2 rounded-[3px] bg-sheet p-5 shadow-2xl">
          <AlertDialog.Title className="text-lg">{title}</AlertDialog.Title>
          <AlertDialog.Description asChild><div className="mt-2 text-soft">{body}</div></AlertDialog.Description>
          <div className="mt-5 flex justify-end gap-2">
            <AlertDialog.Cancel asChild><Button>{t("Go back")}</Button></AlertDialog.Cancel>
            <AlertDialog.Action asChild><Button kind={danger ? "danger" : "primary"} onClick={onConfirm}>{action}</Button></AlertDialog.Action>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
export function Menu({ trigger, items, align = "end" }: { trigger: ReactNode; align?: "start" | "end"; items: ({ label: string; icon?: ReactNode; onSelect: () => void; danger?: boolean; checked?: boolean } | null)[] }) {
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>{trigger}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={align} sideOffset={4} className="z-50 max-h-[70dvh] min-w-52 overflow-y-auto rounded-[3px] border border-rule bg-sheet py-1 shadow-lg">
          {items.map((it, i) => it === null ? <DropdownMenu.Separator key={i} className="my-1 border-t" /> : (
            <DropdownMenu.Item key={i} onSelect={it.onSelect} className={cn("flex cursor-pointer items-center gap-2.5 px-3 py-2 outline-none data-[highlighted]:bg-tint [&_svg]:size-4", it.danger && "text-bad")}>
              {it.icon}<span className="flex-1">{it.label}</span>{it.checked && <Check aria-hidden />}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
export function Tabs({ tabs, value, onChange }: { tabs: { value: string; label: string; content: ReactNode; count?: number }[]; value?: string; onChange?: (v: string) => void }) {
  return (
    <T.Root defaultValue={tabs[0]?.value} {...(value !== undefined ? { value } : {})} onValueChange={onChange} className="flex min-h-0 flex-1 flex-col">
      <T.List className="flex shrink-0 gap-5 overflow-x-auto border-b px-5">
        {tabs.map((x) => (
          <T.Trigger key={x.value} value={x.value} className="-mb-px border-b-3 border-transparent py-2.5 whitespace-nowrap text-soft hover:text-ink data-[state=active]:border-mark data-[state=active]:font-medium data-[state=active]:text-ink">
            {x.label}{x.count ? <span className="num ms-1.5 text-soft">{x.count}</span> : null}
          </T.Trigger>
        ))}
      </T.List>
      {tabs.map((x) => <T.Content key={x.value} value={x.value} className="min-h-0 flex-1 overflow-y-auto outline-none">{x.content}</T.Content>)}
    </T.Root>
  );
}

export const Skeleton = ({ className }: { className?: string }) => <div aria-hidden className={cn("animate-pulse rounded-[2px] bg-black/7", className)} />;
export function Loading({ rows = 6 }: { rows?: number }) {
  const { t } = useTranslation();
  return <div role="status" className="space-y-3 p-5"><span className="sr-only">{t("Loading")}</span>{Array.from({ length: rows }, (_, i) => <Skeleton key={i} className={cn("h-5", i % 3 === 2 && "w-2/3")} />)}</div>;
}
export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <div className="flex flex-col items-start gap-2 px-5 py-10"><p className="text-base font-medium">{title}</p>{children && <div className="max-w-xl text-soft">{children}</div>}{action && <div className="mt-2">{action}</div>}</div>;
}
export function errorText(e: unknown, t: (s: string) => string): string {
  if (e instanceof NetworkError) return t("No connection. Check the network and try again.");
  return e instanceof Error ? t(e.message) : t("Something went wrong");
}
export function Failed({ error, retry }: { error: unknown; retry?: () => void }) {
  const { t } = useTranslation();
  const offline = error instanceof NetworkError;
  return (
    <div role="alert" className="flex flex-col items-start gap-3 px-5 py-8">
      <p className="flex items-center gap-2 font-medium">{offline ? <WifiOff className="size-5" aria-hidden /> : <AlertTriangle className="size-5 text-bad" aria-hidden />}{errorText(error, t)}</p>
      {error instanceof ApiError && error.requestId && <p className="text-[13px] text-soft">{t("Reference for support: {{id}}", { id: error.requestId })}</p>}
      {retry && <Button size="sm" onClick={retry}>{t("Try again")}</Button>}
    </div>
  );
}
export function Notice({ tone = "info", children, className }: { tone?: "info" | "warn" | "bad" | "good"; children: ReactNode; className?: string }) {
  const Icon = tone === "info" ? Info : tone === "good" ? Check : AlertTriangle;
  return (
    <div className={cn("flex gap-2.5 rounded-[3px] px-3 py-2.5", { info: "bg-tint text-blue", warn: "bg-warn-bg text-warn", bad: "bg-bad-bg text-bad", good: "bg-good-bg text-good" }[tone], className)}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden /><div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

// --- toasts ---
interface Toast { id: number; text: string; tone: "good" | "bad" | "info" }
let toasts: Toast[] = [];
const subs = new Set<() => void>();
const emit = (next: Toast[]) => { toasts = next; subs.forEach((f) => f()); };
export function toast(text: string, tone: Toast["tone"] = "good") {
  const id = Date.now() + Math.random();
  emit([...toasts.slice(-2), { id, text, tone }]);
  setTimeout(() => emit(toasts.filter((x) => x.id !== id)), tone === "bad" ? 9000 : 4500);
}
export function Toaster() {
  const list = useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => toasts);
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-4 bottom-20 z-[70] flex flex-col items-center gap-2 sm:bottom-6">
      <AnimatePresence>{list.map((x) => (
        <motion.div key={x.id} layout initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
          className={cn("pointer-events-auto flex max-w-lg items-start gap-2.5 rounded-[3px] px-4 py-2.5 text-white shadow-lg", x.tone === "bad" ? "bg-bad" : "bg-ink")}>
          {x.tone === "bad" ? <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden /> : <Check className="mt-0.5 size-4 shrink-0" aria-hidden />}{x.text}
        </motion.div>
      ))}</AnimatePresence>
    </div>
  );
}
export function useDebounced<V>(value: V, ms = 250): V {
  const [v, set] = useState(value);
  useEffect(() => { const id = setTimeout(() => set(value), ms); return () => clearTimeout(id); }, [value, ms]);
  return v;
}

/** Page heading set like a drawing title block: the name, then ruled cells with the facts that identify the sheet. */
export function TitleBlock({ title, cells = [], actions }: { title: ReactNode; cells?: [string, ReactNode][]; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-stretch border border-rule bg-sheet">
      <h1 className="flex min-w-56 flex-1 items-center px-4 py-3 text-xl leading-7">{title}</h1>
      {cells.map(([k, v]) => <div key={k} className="hidden min-w-28 flex-col justify-center border-s border-rule px-3.5 py-2 md:flex"><span className="cap">{k}</span><span className="font-medium">{v}</span></div>)}
      {actions && <div className="flex flex-wrap items-center gap-2 px-4 py-2.5 md:border-s md:border-rule">{actions}</div>}
    </div>
  );
}
export function Panel({ title, action, children, className }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("sheet min-w-0", className)}>
      {title && <div className="flex min-h-11 flex-wrap items-center justify-between gap-2 border-b px-4 py-1.5"><h2 className="text-[15px]">{title}</h2>{action}</div>}
      {children}
    </section>
  );
}

/** Wide content that scrolls sideways. When it does, the keyboard can reach and scroll it too. */
export function Scroll({ className, children, ...rest }: React.HTMLAttributes<HTMLDivElement>) {
  const ref = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const el = ref.current!;
    const check = () => setWide(el.scrollWidth > el.clientWidth + 1);
    const seen = new ResizeObserver(check);
    seen.observe(el);
    for (const child of el.children) seen.observe(child);
    return () => seen.disconnect();
  }, [children]);
  return <div ref={ref} tabIndex={wide ? 0 : undefined} className={cn("overflow-x-auto", className)} {...rest}>{children}</div>;
}
