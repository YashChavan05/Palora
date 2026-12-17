const GRADIENTS = ["from-purple-500 to-blue-500", "from-pink-500 to-rose-500", "from-teal-500 to-cyan-500",
  "from-orange-500 to-amber-500", "from-indigo-500 to-violet-500"];

export function CompanionAvatar({ name, size = 40 }: { name?: string | null; size?: number }) {
  const n = name || "?";
  const initials = n.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  const g = GRADIENTS[[...n].reduce((a, c) => a + c.charCodeAt(0), 0) % GRADIENTS.length];
  return (
    <div className={`rounded-full bg-gradient-to-br ${g} flex items-center justify-center text-white font-semibold shrink-0`}
      style={{ width: size, height: size, fontSize: size * 0.38, boxShadow: "0 3px 10px hsl(0 0% 0% / .35)" }}>
      {initials}
    </div>
  );
}

export const timeAgo = (iso?: string | null) => {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 604800) return `${Math.floor(s / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
};
