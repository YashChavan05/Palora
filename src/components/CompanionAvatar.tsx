const GRADIENTS = ["from-purple-500 to-blue-500", "from-pink-500 to-rose-500", "from-teal-500 to-cyan-500",
  "from-orange-500 to-amber-500", "from-indigo-500 to-violet-500"];

/** Animated avatar (8.1): breathes while idle, blinks, and talks while speaking; mouth also follows the user's mic `level`. */
export function AnimatedAvatar({ name, size = 140, speaking = false, level = 0 }: { name?: string | null; size?: number; speaking?: boolean; level?: number }) {
  const n = name || "?";
  const g = GRADIENTS[[...n].reduce((a, c) => a + c.charCodeAt(0), 0) % GRADIENTS.length];
  const mouth = 3 + level * 6;
  return (
    <div className={`rounded-full bg-gradient-to-br ${g} relative shrink-0 animate-[breathe_4s_ease-in-out_infinite]`}
      style={{ width: size, height: size, boxShadow: "0 6px 24px hsl(0 0% 0% / .4)" }} role="img" aria-label={`${n}${speaking ? " speaking" : ""}`}>
      <style>{"@keyframes breathe{0%,100%{transform:scale(1)}50%{transform:scale(1.03)}}@keyframes blink{0%,94%,100%{transform:scaleY(1)}97%{transform:scaleY(.1)}}@keyframes talk{0%,100%{transform:scaleY(1)}25%{transform:scaleY(4)}50%{transform:scaleY(2)}75%{transform:scaleY(5)}}"}</style>
      {[0.33, 0.67].map((x) => (
        <span key={x} className="absolute bg-white rounded-full animate-[blink_4.5s_infinite]"
          style={{ width: size * 0.09, height: size * 0.12, left: size * x - size * 0.045, top: size * 0.36 }} />
      ))}
      <span className={`absolute bg-white/90 rounded-full transition-all duration-100 ${speaking ? "animate-[talk_.45s_ease-in-out_infinite]" : ""}`}
        style={{ width: size * 0.26, height: mouth * (size / 140), left: size * 0.37, top: size * 0.64 }} />
    </div>
  );
}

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
