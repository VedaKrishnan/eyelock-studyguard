"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, Bot, Plus, Send, Trash2, User as UserIcon } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel, StatusBanner } from "@/components/StatusBanner";
import { useRequireRole } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";
import { ChatMessage, LearningMaterial, Subject } from "@/types/api";

const MODES = [
  { key: "tutor", label: "Tutor" },
  { key: "explain", label: "Explain Concept" },
  { key: "examples", label: "Worked Examples" },
  { key: "revision", label: "Revision Sheet" },
] as const;

export default function StudentAIChatPage() {
  const { checkingAuth } = useRequireRole("student");
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [materials, setMaterials] = useState<LearningMaterial[]>([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string>("");
  const [mode, setMode] = useState<"tutor" | "explain" | "examples" | "revision">("tutor");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sourcesByMsgId, setSourcesByMsgId] = useState<Record<string, string[]>>({});
  const [ollamaModel, setOllamaModel] = useState("llama3.2");
  const [prompt, setPrompt] = useState("");
  const [matTitle, setMatTitle] = useState("");
  const [matContent, setMatContent] = useState("");
  const [showMaterials, setShowMaterials] = useState(false);
  const [savingMaterial, setSavingMaterial] = useState(false);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const inFlightRef = useRef(false);

  const loadChat = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [subjs, hist, mats] = await Promise.all([
        apiRequest<Subject[]>("/student/subjects"),
        apiRequest<{ messages: ChatMessage[]; ollama_model: string }>("/chat/messages"),
        apiRequest<LearningMaterial[]>("/learning/materials"),
      ]);
      setSubjects(subjs);
      setMessages(hist.messages);
      setOllamaModel(hist.ollama_model);
      setMaterials(mats);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load AI chat history");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!checkingAuth) loadChat();
  }, [checkingAuth, loadChat]);

  const sendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = prompt.trim();
    if (!text || sending || inFlightRef.current) return;
    inFlightRef.current = true;
    setSending(true);
    setError(null);
    try {
      const reply = await apiRequest<ChatMessage>("/chat/ask", {
        method: "POST",
        body: {
          message: text,
          subject_id: selectedSubjectId || null,
          mode,
        },
        timeoutMs: 185000,
      });
      if (reply.sources_used && reply.sources_used.length > 0) {
        setSourcesByMsgId((prev) => ({ ...prev, [reply.id]: reply.sources_used || [] }));
      }
      setPrompt("");
      await loadChat();
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : "Ollama AI Tutor could not respond. Check that Ollama is running."
      );
    } finally {
      inFlightRef.current = false;
      setSending(false);
    }
  };

  const addMaterial = async (e: React.FormEvent) => {
    e.preventDefault();
    if (matTitle.trim().length < 2 || matContent.trim().length < 10) {
      setError("Material title (>=2 chars) and study content (>=10 chars) are required.");
      return;
    }
    setSavingMaterial(true);
    setError(null);
    setSuccess(null);
    try {
      await apiRequest<LearningMaterial>("/learning/materials", {
        method: "POST",
        body: {
          title: matTitle.trim(),
          subject_id: selectedSubjectId || null,
          source_type: "study_material",
          content_text: matContent.trim(),
        },
      });
      setMatTitle("");
      setMatContent("");
      setSuccess("Study material saved to your RAG knowledge base.");
      await loadChat();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not save study material");
    } finally {
      setSavingMaterial(false);
    }
  };

  const deleteMaterial = async (id: string) => {
    setError(null);
    try {
      await apiRequest(`/learning/materials/${id}`, { method: "DELETE" });
      await loadChat();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not delete study material");
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-navy-950 p-8">
        <LoadingPanel label="Loading AI Tutor..." />
      </div>
    );
  }

  return (
    <AppShell
      role="student"
      title={`AI Tutor (${ollamaModel})`}
      subtitle="Ask subject questions grounded in your saved RAG study materials via Ollama Llama."
    >
      <StatusBanner error={error} success={success} onRetry={loadChat} />

      <div className="mb-4 flex items-center justify-between">
        <p className="text-xs text-slate-400">
          RAG Study Materials Indexed: <span className="font-semibold text-cyanbrand-400">{materials.length}</span>
        </p>
        <button
          type="button"
          onClick={() => setShowMaterials((v) => !v)}
          className="sg-btn-ghost"
        >
          <BookOpen className="h-4 w-4" />
          {showMaterials ? "Hide Study Materials" : "Manage RAG Materials"}
        </button>
      </div>

      {showMaterials && (
        <section className="sg-card mb-6 space-y-4">
          <h2 className="text-sm font-bold text-white">Attach Study Notes / Material for RAG</h2>
          <form onSubmit={addMaterial} className="space-y-3">
            <input
              className="sg-input"
              value={matTitle}
              onChange={(e) => setMatTitle(e.target.value)}
              placeholder="Material title (e.g., Chapter 4 Optics Notes)"
            />
            <textarea
              rows={3}
              className="sg-input"
              value={matContent}
              onChange={(e) => setMatContent(e.target.value)}
              placeholder="Paste study notes, definitions, or textbook excerpts..."
            />
            <button type="submit" disabled={savingMaterial} className="sg-btn-secondary">
              <Plus className="h-4 w-4" />
              {savingMaterial ? "Saving..." : "Save Study Material"}
            </button>
          </form>

          {materials.length > 0 && (
            <div className="space-y-2 border-t border-slate-800 pt-3">
              {materials.map((m) => (
                <div
                  key={m.id}
                  className="flex items-start justify-between gap-3 rounded-xl border border-slate-800 bg-navy-950/70 p-3"
                >
                  <div>
                    <p className="text-xs font-semibold text-white">{m.title}</p>
                    <p className="mt-1 line-clamp-2 text-xs text-slate-400">{m.content_text}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => deleteMaterial(m.id)}
                    className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-500/10 hover:text-rose-300"
                    title="Delete material"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <div className="sg-card flex h-[70vh] flex-col">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
          <div className="flex flex-wrap gap-2">
            {MODES.map((m) => (
              <button
                key={m.key}
                type="button"
                onClick={() => setMode(m.key)}
                className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                  mode === m.key
                    ? "bg-electric-600 text-white"
                    : "border border-slate-700 bg-navy-950 text-slate-300 hover:text-white"
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>

          <select
            aria-label="Filter by subject"
            className="sg-input w-full sm:w-56"
            value={selectedSubjectId}
            onChange={(e) => setSelectedSubjectId(e.target.value)}
          >
            <option value="">All Subjects (General)</option>
            {subjects.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto pr-1">
          {loading && messages.length === 0 ? (
            <LoadingPanel label="Loading conversation history..." />
          ) : messages.length === 0 ? (
            <div className="flex h-full items-center justify-center text-center text-sm text-slate-400">
              Ask your Ollama Llama tutor to explain a concept, walk through an example problem, or reference your saved RAG notes.
            </div>
          ) : (
            messages.map((msg) => {
              const isUser = msg.role === "user";
              const cited = sourcesByMsgId[msg.id] || msg.sources_used || [];
              return (
                <div
                  key={msg.id}
                  className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
                >
                  {!isUser && (
                    <div className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-cyanbrand-500/20 text-cyanbrand-400">
                      <Bot className="h-4 w-4" />
                    </div>
                  )}
                  <div
                    className={`max-w-[82%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                      isUser
                        ? "bg-electric-600 text-white"
                        : "border border-slate-800 bg-navy-950/90 text-slate-100"
                    }`}
                  >
                    <p className="mb-1 text-[11px] font-semibold opacity-75">
                      {isUser ? "You" : `Llama Tutor (${msg.model_name || ollamaModel})`}
                    </p>
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                    {!isUser && cited.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5 border-t border-slate-800 pt-2">
                        {cited.map((src) => (
                          <span
                            key={src}
                            className="rounded-md bg-cyanbrand-500/15 px-2 py-0.5 text-[10px] font-semibold text-cyanbrand-300"
                          >
                            Source: {src}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  {isUser && (
                    <div className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-electric-600/25 text-electric-500">
                      <UserIcon className="h-4 w-4" />
                    </div>
                  )}
                </div>
              );
            })
          )}
          {sending && (
            <div className="flex justify-start gap-3">
              <div className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-cyanbrand-500/20 text-cyanbrand-400">
                <Bot className="h-4 w-4 animate-pulse" />
              </div>
              <div className="rounded-2xl border border-slate-800 bg-navy-950/90 px-4 py-3 text-sm text-slate-300">
                Thinking with {ollamaModel}...
              </div>
            </div>
          )}
        </div>

        <form onSubmit={sendMessage} className="mt-4 flex gap-3 border-t border-slate-800 pt-4">
          <input
            className="sg-input flex-1"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Ask a question about your subject..."
          />
          <button type="submit" disabled={sending || !prompt.trim()} className="sg-btn-primary">
            <Send className="h-4 w-4" />
            {sending ? "Thinking..." : "Send"}
          </button>
        </form>
      </div>
    </AppShell>
  );
}
