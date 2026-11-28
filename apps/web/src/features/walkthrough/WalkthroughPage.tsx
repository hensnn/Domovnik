import { useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  ArrowLeft,
  Camera,
  Check,
  ChevronRight,
  Mic,
  Plus,
  SkipForward,
  Undo2,
} from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router-dom";

import { api_, useApiMutation } from "../../api/hooks";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
  errorMessage,
  useToast,
} from "../../components/ui";
import { setCurrentLocation } from "../../lib/currentLocation";
import AssistantDrawer from "../assistant/AssistantDrawer";
import { useAuth } from "../auth/AuthProvider";
import { useWalkthrough, useWalkthroughRoom, walkthroughApi } from "./api";
import {
  PLACE_KINDS,
  type RoomSummary,
  type Stop,
  type StopState,
  nextRoom,
  nextStop,
  percent,
  resolved,
} from "./logic";

const STATE_TONE = {
  todo: "slate",
  in_progress: "amber",
  done: "green",
  skipped: "slate",
} as const;

/** Obchůzka: plnění databáze místnost po místnosti. */
export default function WalkthroughPage() {
  const { id } = useParams();
  return id ? <RoomView key={id} id={id} /> : <OverviewView />;
}

function ProgressBar({ done, total, label }: { done: number; total: number; label: string }) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={total}
      aria-valuenow={done}
      className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
    >
      <div
        className="h-full rounded-full bg-brand-600 transition-all"
        style={{ width: `${percent(done, total)}%` }}
      />
    </div>
  );
}

function OverviewView() {
  const { t } = useTranslation();
  const { data, isPending, isError, error } = useWalkthrough();
  if (isPending) return <Spinner />;
  if (isError)
    return (
      <p role="alert" className="p-4 text-red-600">
        {errorMessage(error)}
      </p>
    );
  return (
    <div className="mx-auto max-w-3xl space-y-4 p-3 md:p-5">
      <div>
        <h1 className="text-xl font-bold">{t("walkthrough.title")}</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{t("walkthrough.intro")}</p>
      </div>
      {data.rooms.length === 0 ? (
        <EmptyState
          title={t("walkthrough.empty")}
          hint={t("walkthrough.emptyHint")}
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Link to="/locations" className="text-sm font-medium text-brand-700">
                {t("walkthrough.toLocations")}
              </Link>
              <Link to="/onboarding?part=household" className="text-sm font-medium text-brand-700">
                {t("walkthrough.toOnboarding")}
              </Link>
            </div>
          }
        />
      ) : (
        <>
          <Card className="space-y-2">
            <p className="text-sm font-medium">
              {t("walkthrough.total", { done: data.stops_resolved, total: data.stops_total })}
            </p>
            <ProgressBar
              done={data.stops_resolved}
              total={data.stops_total}
              label={t("walkthrough.title")}
            />
            {data.stops_total > 0 && data.stops_resolved === data.stops_total && (
              <p className="text-sm text-emerald-700 dark:text-emerald-400">
                {t("walkthrough.allDone")}
              </p>
            )}
          </Card>
          <ul className="space-y-2">
            {data.rooms.map((room) => (
              <li key={room.location.id}>
                <RoomCard room={room} />
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function RoomCard({ room }: { room: RoomSummary }) {
  const { t } = useTranslation();
  return (
    <Link
      to={`/walkthrough/${room.location.id}`}
      className="block rounded-xl border border-slate-200 bg-white p-4 hover:border-brand-500 dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex items-center gap-2">
        <span className="min-w-0 flex-1">
          <span className="block truncate font-semibold">{room.location.name}</span>
          <span className="block truncate text-xs text-slate-500">
            {room.location.full_name} · {t("walkthrough.items", { count: room.item_count })}
          </span>
        </span>
        <Badge tone={STATE_TONE[room.state]}>{t(`walkthrough.state.${room.state}`)}</Badge>
        <ChevronRight className="size-5 shrink-0 text-slate-400" aria-hidden />
      </div>
      <div className="mt-3 flex items-center gap-3">
        <div className="flex-1">
          <ProgressBar done={resolved(room)} total={room.stops_total} label={room.location.name} />
        </div>
        <span className="shrink-0 text-xs text-slate-500">
          {t("walkthrough.roomProgress", { done: resolved(room), total: room.stops_total })}
        </span>
      </div>
    </Link>
  );
}

function RoomView({ id }: { id: string }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const canWrite = can("items:write");
  const qc = useQueryClient();
  const room = useWalkthroughRoom(id);
  const overview = useWalkthrough();
  const [picked, setPicked] = useState<string | null>(null);
  const [dictating, setDictating] = useState(false);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const stops = room.data?.stops ?? [];
  // zastávka vybraná ručně, jinak první čekající
  const current = stops.find((s) => s.id === picked) ?? nextStop(stops) ?? null;

  // „Jsem tady“ jde s uživatelem: fotka i asistent pak ukládají sem
  useEffect(() => {
    if (current) setCurrentLocation(current.id);
  }, [current?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const refresh = () => void qc.invalidateQueries({ queryKey: ["walkthrough"] });
  const mark = useApiMutation(
    (vars: { stop: Stop; state: StopState }) => walkthroughApi.mark(vars.stop.id, vars.state),
    {
      invalidate: false,
      onSuccess: (_res, vars) => {
        setError(null);
        // po vyřízení jdi na další čekající; po vrácení zůstaň na téže zastávce
        setPicked(
          vars.state === "todo" ? vars.stop.id : (nextStop(stops, vars.stop.id)?.id ?? null),
        );
        refresh();
      },
    },
  );

  if (room.isPending) return <Spinner />;
  if (room.isError)
    return (
      <div className="space-y-2 p-4">
        <p role="alert" className="text-red-600">
          {errorMessage(room.error)}
        </p>
        <Link to="/walkthrough" className="text-sm font-medium text-brand-700">
          {t("walkthrough.back")}
        </Link>
      </div>
    );

  const data = room.data;
  const done = resolved(data);
  const following = overview.data ? nextRoom(overview.data.rooms, id) : null;
  const setState = (stop: Stop, state: StopState) =>
    mark.mutate({ stop, state }, { onError: (e) => setError(errorMessage(e)) });

  return (
    <div className="mx-auto max-w-3xl space-y-4 p-3 md:p-5">
      <Link
        to="/walkthrough"
        className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 dark:text-brand-100"
      >
        <ArrowLeft className="size-4" /> {t("walkthrough.back")}
      </Link>
      <div>
        <h1 className="text-xl font-bold">{data.location.name}</h1>
        <p className="text-xs text-slate-500">{data.location.full_name}</p>
      </div>
      <Card className="space-y-2">
        <p className="text-sm font-medium">
          {t("walkthrough.total", { done, total: data.stops_total })}
        </p>
        <ProgressBar done={done} total={data.stops_total} label={data.location.name} />
      </Card>

      {current ? (
        <Card className="space-y-3 border-brand-300 dark:border-brand-700/60">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
              {t("walkthrough.current")}
            </p>
            <h2 className="text-lg font-semibold">{current.name}</h2>
            <p className="text-xs text-slate-500">
              {t(`kind.${current.kind}`)} ·{" "}
              {t("walkthrough.items", { count: current.direct_item_count })}
            </p>
          </div>
          {canWrite && (
            <>
              <div className="grid grid-cols-2 gap-2">
                <Link
                  to={`/add-photo?location_id=${current.id}`}
                  className="flex min-h-12 items-center justify-center gap-2 rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-white hover:bg-brand-700"
                >
                  <Camera className="size-5" /> {t("walkthrough.photo")}
                </Link>
                <Button className="min-h-12" onClick={() => setDictating(true)}>
                  <Mic className="size-5" /> {t("walkthrough.dictate")}
                </Button>
              </div>
              <Button size="sm" variant="ghost" onClick={() => setAdding(true)}>
                <Plus className="size-4" /> {t("walkthrough.addPlace")}
              </Button>
              <div className="flex flex-wrap gap-2 border-t border-slate-200 pt-3 dark:border-slate-800">
                {current.state === "todo" ? (
                  <>
                    <Button
                      variant="primary"
                      disabled={mark.isPending}
                      onClick={() => setState(current, "done")}
                    >
                      <Check className="size-4" /> {t("walkthrough.done")}
                    </Button>
                    <Button disabled={mark.isPending} onClick={() => setState(current, "skipped")}>
                      <SkipForward className="size-4" /> {t("walkthrough.skip")}
                    </Button>
                  </>
                ) : (
                  <Button disabled={mark.isPending} onClick={() => setState(current, "todo")}>
                    <Undo2 className="size-4" /> {t("walkthrough.reopen")}
                  </Button>
                )}
              </div>
            </>
          )}
          {error && (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          )}
        </Card>
      ) : (
        <Card className="space-y-2">
          <p className="font-medium text-emerald-700 dark:text-emerald-400">
            {t("walkthrough.roomDone")}
          </p>
          {following && (
            <Link
              to={`/walkthrough/${following.location.id}`}
              className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 dark:text-brand-100"
            >
              {t("walkthrough.nextRoom", { name: following.location.name })}
              <ChevronRight className="size-4" />
            </Link>
          )}
        </Card>
      )}

      <section aria-label={t("walkthrough.stops")}>
        <h2 className="mb-2 font-semibold">{t("walkthrough.stops")}</h2>
        <ul className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900">
          {stops.map((stop) => (
            <li key={stop.id}>
              <button
                type="button"
                aria-current={stop.id === current?.id}
                onClick={() => setPicked(stop.id)}
                className={clsx(
                  "flex w-full items-center gap-2 px-3 py-2.5 text-left text-sm hover:bg-slate-50 dark:hover:bg-slate-800/50",
                  stop.id === current?.id && "bg-brand-50 dark:bg-brand-700/20",
                )}
                style={{ paddingLeft: `${0.75 + stop.depth * 1.25}rem` }}
              >
                <span
                  className={clsx(
                    "min-w-0 flex-1 truncate",
                    stop.state !== "todo" && "text-slate-500",
                  )}
                >
                  {stop.name}
                </span>
                <span className="shrink-0 text-xs text-slate-500">
                  {t("walkthrough.items", { count: stop.direct_item_count })}
                </span>
                <Badge tone={STATE_TONE[stop.state]}>{t(`walkthrough.state.${stop.state}`)}</Badge>
              </button>
            </li>
          ))}
        </ul>
      </section>

      {current && (
        <>
          <AssistantDrawer
            key={`${current.id}:${dictating}`}
            open={dictating}
            onClose={() => {
              setDictating(false);
              refresh();
            }}
            examples={[t("walkthrough.assistantExamples.a"), t("walkthrough.assistantExamples.b")]}
            hint={t("walkthrough.assistantHint")}
            contextLocationId={current.id}
            dictation
          />
          <NewPlaceDialog
            key={current.id}
            open={adding}
            parent={current}
            onClose={() => setAdding(false)}
            onCreated={refresh}
          />
        </>
      )}
    </div>
  );
}

/** Rychlé založení police / nábytku pod aktuální zastávkou. */
function NewPlaceDialog({
  open,
  parent,
  onClose,
  onCreated,
}: {
  open: boolean;
  parent: Stop;
  onClose: () => void;
  onCreated: () => void;
}) {
  const { t } = useTranslation();
  const toast = useToast();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<string>("shelf");
  const [error, setError] = useState<string | null>(null);
  const create = useApiMutation(
    () => api_.createLocation({ name: name.trim(), kind, parent_id: parent.id }),
    {
      onSuccess: () => {
        toast(t("walkthrough.newPlace.created"));
        setName("");
        setError(null);
        onCreated();
        onClose();
      },
    },
  );
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(undefined, { onError: (err) => setError(errorMessage(err)) });
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t("walkthrough.newPlace.title", { name: parent.name })}
    >
      <form onSubmit={submit} className="space-y-3">
        <Field label={t("walkthrough.newPlace.name")} error={error}>
          {(fid) => (
            <Input id={fid} autoFocus value={name} onChange={(e) => setName(e.target.value)} />
          )}
        </Field>
        <Field label={t("walkthrough.newPlace.kind")}>
          {(fid) => (
            <Select id={fid} value={kind} onChange={(e) => setKind(e.target.value)}>
              {PLACE_KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`kind.${k}`)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button type="submit" variant="primary" disabled={create.isPending || !name.trim()}>
            {t("walkthrough.newPlace.create")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
