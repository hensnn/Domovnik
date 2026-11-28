// Diktování bez rukou: čistá logika. Každá rozpoznaná věta je buď další řádek seznamu,
// nebo hlasový povel („hotovo“, „smaž poslední“).

export interface DictationLine {
  id: number;
  text: string;
}

export type DictationCommand =
  { kind: "finish" } | { kind: "undo" } | { kind: "noop" } | { kind: "line"; text: string };

/** Malá písmena, bez diakritiky a interpunkce – povely se porovnávají v této podobě. */
export const normalizeSpeech = (s: string) =>
  s
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[.,!?;:]/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const FINISH = ["hotovo", "konec", "to je vse", "to je vsechno", "odeslat", "odesli to"];
const UNDO = [
  "smaz posledni",
  "zrus posledni",
  "oprav posledni",
  "posledni smazat",
  "posledni spatne",
];
const NEXT = /^(dalsi|a dalsi|pak|potom)\b\s*/;

/** Rozliší povel od obsahu. Povel musí být celá věta – „hotovo“ uprostřed věty je obsah. */
export function parseSegment(raw: string): DictationCommand {
  const norm = normalizeSpeech(raw);
  if (!norm) return { kind: "noop" };
  if (FINISH.includes(norm)) return { kind: "finish" };
  if (UNDO.includes(norm)) return { kind: "undo" };
  const prefix = NEXT.exec(norm);
  if (prefix) {
    // „další tři baterie“ → „tři baterie“; samotné „další“ jen odděluje položky
    const words = raw.trim().split(/\s+/);
    const drop = prefix[0].trim().split(" ").length;
    const rest = words.slice(drop).join(" ").trim();
    return rest ? { kind: "line", text: rest } : { kind: "noop" };
  }
  return { kind: "line", text: raw.trim() };
}

/** Použije povel na seznam řádků (povel „finish“ seznam nemění – řeší ho volající). */
export function applyCommand(
  lines: DictationLine[],
  cmd: DictationCommand,
  nextId: number,
): DictationLine[] {
  if (cmd.kind === "line") return [...lines, { id: nextId, text: cmd.text }];
  if (cmd.kind === "undo") return lines.slice(0, -1);
  return lines;
}

/** Zpráva pro asistenta: jedna položka na řádek (prázdné řádky vypadnou). */
export const composeMessage = (lines: DictationLine[]) =>
  lines
    .map((l) => l.text.trim())
    .filter(Boolean)
    .join("\n");
