import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { Bell } from "lucide-react";
import { Sidebar } from "./Sidebar";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";

function NotificationBell() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { user } = useAuth();
  const seen = useRef<Set<string> | null>(null);
  const { data } = useQuery({ queryKey: ["notifications"], queryFn: api.notifications, refetchInterval: 60_000 });

  // Toast (and optionally a browser notification) for anything new since the last poll.
  useEffect(() => {
    if (!data) return;
    const ids = new Set(data.items.map((n) => n.id));
    if (seen.current) {
      for (const n of data.items.filter((n) => !n.read && !seen.current!.has(n.id))) {
        toast(n.title, { description: n.body, action: { label: "Open", onClick: () => navigate(`/chat?id=${n.chat_id}`) } });
        if (user?.settings.browser_notifications && "Notification" in window && Notification.permission === "granted")
          new Notification(n.title, { body: n.body });
        qc.invalidateQueries({ queryKey: ["chats"] });
      }
    }
    seen.current = ids;
  }, [data, navigate, qc, user]);

  const openItem = async (chatId: string, id: string) => {
    setOpen(false);
    await api.markRead([id]).catch(() => {});
    qc.invalidateQueries({ queryKey: ["notifications"] });
    navigate(`/chat?id=${chatId}`);
  };
  const readAll = async () => {
    await api.markRead().catch(() => {});
    qc.invalidateQueries({ queryKey: ["notifications"] });
  };

  return (
    <div className="fixed top-4 right-5 z-50">
      <button aria-label="Notifications" onClick={() => setOpen(!open)} className="relative glass w-10 h-10 rounded-full flex items-center justify-center">
        <Bell className="w-4 h-4" />
        {!!data?.unread && (
          <span className="absolute -top-1 -right-1 min-w-5 h-5 px-1 rounded-full bg-palora-pink text-[10px] text-white flex items-center justify-center">
            {data.unread > 9 ? "9+" : data.unread}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 mt-2 w-80 glass-strong rounded-xl p-2 shadow-xl max-h-96 overflow-y-auto scrollbar-thin">
          <div className="flex items-center justify-between px-2 py-1">
            <span className="text-sm font-semibold">Notifications</span>
            {!!data?.unread && <button onClick={readAll} className="text-xs text-palora-purple">Mark all read</button>}
          </div>
          {!data?.items.length && <p className="text-xs text-muted-foreground px-2 py-4">Nothing yet. Your companions will reach out here.</p>}
          {data?.items.map((n) => (
            <button key={n.id} onClick={() => openItem(n.chat_id, n.id)}
              className={`w-full text-left px-2 py-2 rounded-lg hover:bg-muted/40 ${n.read ? "opacity-60" : ""}`}>
              <p className="text-sm font-medium">{n.title}</p>
              <p className="text-xs text-muted-foreground line-clamp-2">{n.body}</p>
              <p className="text-[10px] text-muted-foreground mt-1">{new Date(n.created_at).toLocaleString()}</p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function DashboardLayout({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  return (
    <div className="flex h-screen bg-background overflow-hidden">
      <Sidebar collapsed={collapsed} setCollapsed={setCollapsed} />
      <main className="flex-1 overflow-y-auto scrollbar-thin relative">{children}</main>
      <NotificationBell />
    </div>
  );
}
