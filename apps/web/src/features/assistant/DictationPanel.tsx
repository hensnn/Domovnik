import { Check, Mic, MicOff, Plus, Trash2, X } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, IconButton, Input, useToast } from "../../components/ui";
import { type DictationLine, applyCommand, composeMessage, parseSegment } from "./dictation";
import { useContinuousDictation } from "./voice";

/**
 * Diktování bez rukou: mikrofon zůstává zapnutý a každá věta přibude jako řádek seznamu.
 * „Smaž poslední“ odebere poslední řádek, „hotovo“ odešle celý seznam asistentovi jednou
 * zprávou – vznikne jeden balíček změn. Řádky jde před odesláním upravit i rukou.
 */
export default function DictationPanel({
  onSubmit,
  onClose,
  disabled = false,
}: {
  onSubmit: (text: string) => void;
  onClose: () => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const toast = useToast();
  const [lines, setLines] = useState<DictationLine[]>([]);
  const [manual, setManual] = useState("");
  const counter = useRef(0);
  const latest = useRef<DictationLine[]>([]);
  useEffect(() => {
    latest.current = lines;
  }, [lines]);

  // rozpoznávání volá vždy aktuální obsluhu (ta potřebuje `mic`, který vzniká až pod ní)
  const segmentRef = useRef<(raw: string) => void>(() => {});
  const mic = useContinuousDictation(
    (raw) => segmentRef.current(raw),
    (code) =>
      toast(
        code === "not-allowed" || code === "service-not-allowed"
          ? t("assistant.voice.denied")
          : t("assistant.voice.error", { code }),
        "error",
      ),
  );

  const finish = (list: DictationLine[]) => {
    const message = composeMessage(list);
    if (!message) return;
    mic.stop();
    onSubmit(message);
  };

  useEffect(() => {
    segmentRef.current = (raw: string) => {
      const cmd = parseSegment(raw);
      if (cmd.kind === "finish") return finish(latest.current);
      const next = applyCommand(latest.current, cmd, ++counter.current);
      latest.current = next;
      setLines(next);
    };
  });

  // po otevření rovnou poslouchat (když to prohlížeč umí)
  const started = useRef(false);
  useEffect(() => {
    if (started.current || !mic.supported || disabled) return;
    started.current = true;
    mic.start();
  }, [mic, disabled]);

  const addManual = (e: FormEvent) => {
    e.preventDefault();
    const text = manual.trim();
    if (!text) return;
    setLines([...lines, { id: ++counter.current, text }]);
    setManual("");
  };

  return (
    <section
      aria-label={t("assistant.dictation.title")}
      className="space-y-2 rounded-xl border border-brand-200 bg-brand-50/60 p-3 dark:border-brand-700/40 dark:bg-brand-700/10"
    >
      <div className="flex items-center gap-2">
        <h3 className="mr-auto text-sm font-semibold">{t("assistant.dictation.title")}</h3>
        {mic.supported && (
          <Button
            size="sm"
            aria-pressed={mic.listening}
            onClick={() => (mic.listening ? mic.stop() : mic.start())}
          >
            {mic.listening ? (
              <Mic className="size-4 text-red-600" />
            ) : (
              <MicOff className="size-4" />
            )}
            {mic.listening ? t("assistant.dictation.pause") : t("assistant.dictation.resume")}
          </Button>
        )}
        <IconButton label={t("assistant.dictation.close")} onClick={onClose}>
          <X className="size-4" />
        </IconButton>
      </div>

      <p className="text-xs text-slate-600 dark:text-slate-300">
        {mic.supported ? t("assistant.dictation.hint") : t("assistant.dictation.unsupported")}
      </p>

      {mic.listening && (
        <p role="status" className="flex items-center gap-2 text-sm text-red-600">
          <span className="size-2 animate-pulse rounded-full bg-red-600" aria-hidden />
          {mic.interim || t("assistant.voice.listening")}
        </p>
      )}

      {lines.length > 0 && (
        <ol className="space-y-1" aria-label={t("assistant.dictation.list")}>
          {lines.map((line, i) => (
            <li key={line.id} className="flex items-center gap-2">
              <span className="w-5 shrink-0 text-right text-xs text-slate-500">{i + 1}.</span>
              <Input
                value={line.text}
                aria-label={t("assistant.dictation.line", { n: i + 1 })}
                onChange={(e) =>
                  setLines(
                    lines.map((l) => (l.id === line.id ? { ...l, text: e.target.value } : l)),
                  )
                }
              />
              <IconButton
                label={t("assistant.dictation.remove", { n: i + 1 })}
                onClick={() => setLines(lines.filter((l) => l.id !== line.id))}
              >
                <Trash2 className="size-4" />
              </IconButton>
            </li>
          ))}
        </ol>
      )}

      <form onSubmit={addManual} className="flex gap-2">
        <Input
          value={manual}
          onChange={(e) => setManual(e.target.value)}
          placeholder={t("assistant.dictation.manual")}
          aria-label={t("assistant.dictation.manual")}
        />
        <Button type="submit" disabled={!manual.trim()}>
          <Plus className="size-4" /> {t("assistant.dictation.add")}
        </Button>
      </form>

      <div className="flex justify-end">
        <Button
          variant="primary"
          disabled={disabled || !composeMessage(lines)}
          onClick={() => finish(lines)}
        >
          <Check className="size-4" /> {t("assistant.dictation.send", { count: lines.length })}
        </Button>
      </div>
    </section>
  );
}
