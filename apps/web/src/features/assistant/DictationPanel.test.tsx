import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "../../test/utils";
import DictationPanel from "./DictationPanel";
import type { SpeechRecognitionLike } from "./voice";

/** Falešné rozpoznávání řeči: test do něj „mluví“ přes `say()`. */
class FakeRecognition implements SpeechRecognitionLike {
  static last: FakeRecognition | null = null;
  static created = 0;
  lang = "";
  continuous = false;
  interimResults = false;
  onresult: SpeechRecognitionLike["onresult"] = null;
  onerror: SpeechRecognitionLike["onerror"] = null;
  onend: SpeechRecognitionLike["onend"] = null;
  started = false;
  constructor() {
    FakeRecognition.last = this;
    FakeRecognition.created += 1;
  }
  start() {
    this.started = true;
  }
  stop() {
    this.started = false;
    this.onend?.();
  }
  abort() {
    this.started = false;
  }
  say(text: string) {
    this.onresult?.({
      resultIndex: 0,
      results: [{ isFinal: true, 0: { transcript: text }, length: 1 }],
    });
  }
}

const say = (text: string) => act(() => FakeRecognition.last!.say(text));

beforeEach(() => {
  FakeRecognition.last = null;
  FakeRecognition.created = 0;
  vi.stubGlobal("webkitSpeechRecognition", FakeRecognition);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("DictationPanel", () => {
  it("poslouchá souvisle, skládá seznam a „hotovo“ ho odešle jednou zprávou", () => {
    const onSubmit = vi.fn();
    renderWithProviders(<DictationPanel onSubmit={onSubmit} onClose={() => {}} />);
    const rec = FakeRecognition.last!;
    expect(rec.started && rec.continuous && rec.lang === "cs-CZ").toBe(true);

    say("tři baterie AA");
    say("další lepicí páska");
    say("kladyvo");
    say("smaž poslední");
    expect(screen.getAllByRole("textbox", { name: /^Položka/ })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Hotovo – odeslat 2 položky" })).toBeEnabled();

    // řádek jde před odesláním opravit rukou
    fireEvent.change(screen.getByRole("textbox", { name: "Položka 2" }), {
      target: { value: "lepicí páska oboustranná" },
    });
    say("hotovo");
    expect(onSubmit).toHaveBeenCalledWith("tři baterie AA\nlepicí páska oboustranná");
  });

  it("po odmlce se rozpoznávání samo spustí znovu, dokud ho uživatel nepozastaví", () => {
    vi.useFakeTimers();
    renderWithProviders(<DictationPanel onSubmit={() => {}} onClose={() => {}} />);
    expect(FakeRecognition.created).toBe(1);
    act(() => {
      FakeRecognition.last!.onerror?.({ error: "no-speech" }); // ticho není chyba
      FakeRecognition.last!.onend?.(); // prohlížeč rozpoznávání ukončil
      vi.advanceTimersByTime(300);
    });
    expect(FakeRecognition.created).toBe(2);
    expect(FakeRecognition.last!.started).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Pozastavit" }));
    act(() => vi.advanceTimersByTime(1000));
    expect(FakeRecognition.created).toBe(2); // po pozastavení se už nespouští
    expect(screen.getByRole("button", { name: "Poslouchat" })).toBeInTheDocument();
  });

  it("bez podpory řeči jde seznam napsat a odeslat ručně", () => {
    vi.unstubAllGlobals();
    const onSubmit = vi.fn();
    renderWithProviders(<DictationPanel onSubmit={onSubmit} onClose={() => {}} />);
    expect(screen.getByText(/neumí rozpoznávat řeč/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Přidat položku ručně"), {
      target: { value: "šroubovák" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Přidat" }));
    fireEvent.click(screen.getByRole("button", { name: "Hotovo – odeslat 1 položku" }));
    expect(onSubmit).toHaveBeenCalledWith("šroubovák");
  });
});
