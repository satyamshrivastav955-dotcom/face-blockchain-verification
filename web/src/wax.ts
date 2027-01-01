// The seal: a record's hash pressed into wax, one mark for every hex digit, so no two seals are alike.
// Only paths, no DOM, because the app draws it with React and the verifier without.

export function waxPaths(hash: string): { edge: string; marks: string } {
  const digits = [...hash.replace(/^0x/, "").padEnd(64, "0")].slice(0, 64).map((c) => parseInt(c, 16) || 0);
  const at = (angle: number, r: number) => `${(50 + r * Math.cos(angle)).toFixed(1)} ${(50 + r * Math.sin(angle)).toFixed(1)}`;
  const edge = Array.from({ length: 73 }, (_, i) => {
    const a = (i / 72) * Math.PI * 2;
    return `${i ? "L" : "M"}${at(a, 43 + (digits[i % 64] / 15) * 4 + Math.sin(a * 3 + digits[0] / 15) * 1.6)}`;
  });
  const marks = digits.map((d, i) => {
    const a = (i / 64) * Math.PI * 2 - Math.PI / 2;
    return `M${at(a, 30)}L${at(a, 27 - d * 0.75)}`;
  });
  return { edge: `${edge.join("")}Z`, marks: marks.join("") };
}

export const WAX = { rim: "#8f1d14", face: "#a3261b", groove: "#5f1009", shine: "#e58a7a", mark: "#dd6a58", shineAt: "M14 40A38 38 0 0 1 44 12" } as const;
