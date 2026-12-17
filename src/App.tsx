import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AuthProvider, RequireAuth } from "@/lib/auth";
import Index from "./pages/Index.tsx";
import Auth from "./pages/Auth.tsx";
import Dashboard from "./pages/Dashboard.tsx";
import CompanionEditor from "./pages/CompanionEditor.tsx";
import Chat from "./pages/Chat.tsx";
import VoiceCall from "./pages/VoiceCall.tsx";
import Memories from "./pages/Memories.tsx";
import Insights from "./pages/Insights.tsx";
import Settings from "./pages/Settings.tsx";
import NotFound from "./pages/NotFound.tsx";
import AnonymousChat from "./pages/AnonymousChat.tsx";

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });

const guard = (el: JSX.Element) => <RequireAuth>{el}</RequireAuth>;

const App = () => (
  <QueryClientProvider client={queryClient}>
    <TooltipProvider>
      <Toaster />
      <Sonner position="top-center" />
      <BrowserRouter>
        <AuthProvider>
          <Routes>
            <Route path="/" element={<Index />} />
            <Route path="/auth" element={<Auth />} />
            <Route path="/anonymous-chat" element={<AnonymousChat />} />
            <Route path="/dashboard" element={guard(<Dashboard />)} />
            <Route path="/companions" element={guard(<Dashboard />)} />
            <Route path="/create-companion" element={guard(<CompanionEditor />)} />
            <Route path="/companions/:id/edit" element={guard(<CompanionEditor />)} />
            <Route path="/chat" element={guard(<Chat />)} />
            <Route path="/voice-call" element={guard(<VoiceCall />)} />
            <Route path="/memories" element={guard(<Memories />)} />
            <Route path="/insights" element={guard(<Insights />)} />
            <Route path="/settings" element={guard(<Settings />)} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </AuthProvider>
      </BrowserRouter>
    </TooltipProvider>
  </QueryClientProvider>
);

export default App;
