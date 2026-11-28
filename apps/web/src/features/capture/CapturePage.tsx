import { useQueryClient } from "@tanstack/react-query";
import { Camera, Check, Inbox, Loader2, Mic, RotateCcw, Sparkles, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { ApiError } from "../../api/client";
import { useApiMutation } from "../../api/hooks";
import { LocationSelect } from "../../components/Pickers";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Spinner,
  Textarea,
  errorMessage,
  useToast,
} from "../../components/ui";
import { useOnline } from "../../components/useOnline";
import { enqueueCapture, flushCaptures, queuedCaptures } from "../../lib/captureQueue";
import { useCurrentLocation } from "../../lib/currentLocation";
import ChangeSetCard from "../assistant/ChangeSetCard";
import { useSpeechRecognition } from "../assistant/voice";
import { useAuth } from "../auth/AuthProvider";
import { type CaptureItem, captureApi, sendCapture, useCaptures } from "./api";

const TONE = {
  new: "slate",
  processing: "blue",
  ready: "amber",
  failed: "red",
  done: "green",
  discarded: "slate",
} as const;

/** Rychlý příjem: fotka nebo poznámka na jedno klepnutí, AI ji zpracuje později. */
export default function CapturePage() {
  const { t } = useTranslation();
  const toast = useToast();
  const qc = useQueryClient();
  const { can } = useAuth();
  const canWrite = can("items:write");
  const online = useOnline();
  const list = useCaptures();
  const [here] = useCurrentLocation();
  const [locationId, setLocationId] = useState<string | null>(here);
  const [note, setNote] = useState("");
  const [waiting, setWaiting] = useState(0); // záznamy uložené v telefonu, čekající na síť
  const [busy, setBusy] = useState(false);
  const cameraRef = useRef<HTMLInputElement>(null);

  const refresh = useCallback(() => {
    for (const key of ["captures", "stats"]) void qc.invalidateQueries({ queryKey: [key] });
  }, [qc]);

  // po připojení odešli, co čeká v telefonu
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      if (!online) {
        const pending = await queuedCaptures();
        if (!cancelled) setWaiting(pending.length);
        return;
      }
      const res = await flushCaptures(async (entry) => {
        await sendCapture(entry);
      });
      if (cancelled) return;
      setWaiting(res.left);
      if (res.sent > 0) {
        toast(t("capture.flushed", { count: res.sent }));
        refresh();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [online, refresh, t, toast]);

  const save = async (entry: { kind: "photo" | "text"; text?: string; file?: File }) => {
    const payload = { ...entry, fileName: entry.file?.name, context_location_id: locationId };
    const keepLocal = async () => {
      if (await enqueueCapture(payload)) {
        setWaiting((n) => n + 1);
        toast(t("capture.savedOffline"));
        return true;
      }
      toast(t("capture.offlineFailed"), "error");
      return false;
    };
    setBusy(true);
    try {
      if (!online) return await keepLocal();
      await sendCapture(payload);
      toast(t("capture.saved"));
      refresh();
      return true;
    } catch (e) {
      // výpadek sítě uprostřed odesílání = uložit v telefonu; jiná chyba se ukáže
      if (e instanceof ApiError && e.isNetwork) return await keepLocal();
      toast(errorMessage(e), "error");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const mic = useSpeechRecognition(
    (finalText) => setNote((n) => (n ? `${n} ${finalText}` : finalText)),
    (code) => {
      if (code !== "aborted" && code !== "no-speech")
        toast(t("assistant.voice.error", { code }), "error");
    },
  );

  const process = useApiMutation(() => captureApi.process(), {
    invalidate: false,
    onSuccess: refresh,
  });

  if (!canWrite) {
    return <p className="p-4 text-sm text-slate-500">{t("capture.noPermission")}</p>;
  }
  const data = list.data;

  return (
    <div className="mx-auto max-w-3xl space-y-4 p-3 md:p-5">
      <div>
        <h1 className="text-xl font-bold">{t("capture.title")}</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{t("capture.intro")}</p>
      </div>

      <Card className="space-y-3">
        <Field label={t("capture.location")} hint={t("capture.locationHint")}>
          {(id) => <LocationSelect id={id} value={locationId} onChange={setLocationId} />}
        </Field>
        <input
          ref={cameraRef}
          type="file"
          accept="image/*"
          capture="environment"
          multiple
          className="hidden"
          aria-label={t("capture.photo")}
          onChange={async (e) => {
            const files = [...(e.target.files ?? [])];
            e.target.value = "";
            for (const file of files) await save({ kind: "photo", file, text: note.trim() });
            if (files.length) setNote("");
          }}
        />
        <Button
          variant="primary"
          className="min-h-14 w-full text-base"
          disabled={busy}
          onClick={() => cameraRef.current?.click()}
        >
          {busy ? <Loader2 className="size-5 animate-spin" /> : <Camera className="size-5" />}
          {t("capture.photo")}
        </Button>
        <Field label={t("capture.note")} hint={t("capture.noteHint")}>
          {(id) => (
            <Textarea
              id={id}
              value={note}
              maxLength={4000}
              onChange={(e) => setNote(e.target.value)}
            />
          )}
        </Field>
        <div className="flex flex-wrap gap-2">
          {mic.supported && (
            <Button
              aria-pressed={mic.listening}
              onClick={() => (mic.listening ? mic.stop() : mic.start())}
            >
              <Mic className={mic.listening ? "size-4 text-red-600" : "size-4"} />
              {mic.listening ? mic.interim || t("assistant.voice.listening") : t("capture.dictate")}
            </Button>
          )}
          <Button
            className="ml-auto"
            disabled={busy || !note.trim()}
            onClick={async () => {
              if (await save({ kind: "text", text: note.trim() })) setNote("");
            }}
          >
            <Check className="size-4" /> {t("capture.saveNote")}
          </Button>
        </div>
        {waiting > 0 && (
          <p role="status" className="rounded-lg bg-amber-50 p-2 text-sm dark:bg-amber-950/40">
            {t("capture.waitingOffline", { count: waiting })}
          </p>
        )}
      </Card>

      <section aria-label={t("capture.queue")} className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="mr-auto font-semibold">{t("capture.queue")}</h2>
          {data?.running && (
            <span role="status" className="flex items-center gap-1 text-xs text-slate-500">
              <Loader2 className="size-3 animate-spin" aria-hidden /> {t("capture.running")}
            </span>
          )}
          {data && data.counts.new > 0 && !data.running && (
            <Button
              size="sm"
              disabled={process.isPending}
              onClick={() =>
                process.mutate(undefined, { onError: (e) => toast(errorMessage(e), "error") })
              }
            >
              <Sparkles className="size-4" /> {t("capture.processAll", { count: data.counts.new })}
            </Button>
          )}
        </div>
        {list.isPending ? (
          <Spinner />
        ) : list.isError ? (
          <p role="alert" className="text-sm text-red-600">
            {errorMessage(list.error)}
          </p>
        ) : data!.items.length === 0 ? (
          <EmptyState title={t("capture.empty")} hint={t("capture.emptyHint")} />
        ) : (
          <ul className="space-y-2">
            {data!.items.map((item) => (
              <li key={item.id}>
                <CaptureCard item={item} onChanged={refresh} />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function CaptureCard({ item, onChanged }: { item: CaptureItem; onChanged: () => void }) {
  const { t } = useTranslation();
  const toast = useToast();
  const setStatus = useApiMutation(
    (status: "done" | "discarded" | "new") => captureApi.setStatus(item.id, status),
    { invalidate: false, onSuccess: onChanged },
  );
  const act = (status: "done" | "discarded" | "new") =>
    setStatus.mutate(status, { onError: (e) => toast(errorMessage(e), "error") });
  const busy = setStatus.isPending || item.status === "processing";

  return (
    <Card className="space-y-2">
      <div className="flex items-start gap-3">
        {item.kind === "photo" && item.file_id ? (
          <img
            src={`/api/v1/files/${item.file_id}/thumb`}
            alt=""
            className="size-14 shrink-0 rounded-lg object-cover"
          />
        ) : (
          <span className="flex size-14 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500 dark:bg-slate-800">
            <Inbox className="size-6" aria-hidden />
          </span>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={TONE[item.status]}>{t(`capture.status.${item.status}`)}</Badge>
            {item.context_location?.full_name && (
              <span className="truncate text-xs text-slate-500">
                {item.context_location.full_name}
              </span>
            )}
          </div>
          {item.text && <p className="mt-1 whitespace-pre-wrap break-words text-sm">{item.text}</p>}
          {item.error && (
            <p role="alert" className="mt-1 text-sm text-red-600">
              {item.error}
            </p>
          )}
        </div>
      </div>

      {item.status === "ready" && item.kind === "text" && item.reply && (
        <p className="rounded-lg bg-slate-100 p-2 text-sm dark:bg-slate-800">{item.reply}</p>
      )}
      {item.status === "ready" &&
        item.questions.map((q) => (
          <div key={q.question} role="group" aria-label={q.question} className="space-y-1.5">
            <p className="text-sm font-medium">{q.question}</p>
            <div className="flex flex-wrap gap-1.5">
              {q.options.map((o) => (
                <Link
                  key={o}
                  to={`/assistant?conversation=${item.conversation_id}&prompt=${encodeURIComponent(o)}`}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium hover:border-brand-500 dark:border-slate-700 dark:bg-slate-900"
                >
                  {o}
                </Link>
              ))}
            </div>
          </div>
        ))}
      {item.status === "ready" && item.change_set && (
        <ChangeSetCard changeSet={item.change_set} onChange={onChanged} />
      )}

      <div className="flex flex-wrap gap-2">
        {item.status === "ready" && item.kind === "photo" && item.analysis_id && (
          <Link
            to={`/add-photo?analysis=${item.analysis_id}`}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
          >
            <Check className="size-4" /> {t("capture.review")}
          </Link>
        )}
        {item.status === "ready" && item.kind === "text" && !item.change_set && (
          <Button size="sm" disabled={busy} onClick={() => act("done")}>
            <Check className="size-4" /> {t("capture.markDone")}
          </Button>
        )}
        {item.status === "failed" && (
          <Button size="sm" disabled={busy} onClick={() => act("new")}>
            <RotateCcw className="size-4" /> {t("capture.retry")}
          </Button>
        )}
        <Button
          size="sm"
          variant="ghost"
          className="ml-auto"
          disabled={busy}
          onClick={() => act("discarded")}
        >
          <Trash2 className="size-4" /> {t("capture.discard")}
        </Button>
      </div>
    </Card>
  );
}
