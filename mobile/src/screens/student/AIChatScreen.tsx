import React, { useCallback, useMemo, useRef, useState } from "react";
import {
  FlatList,
  KeyboardAvoidingView,
  ListRenderItem,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect } from "@react-navigation/native";
import { apiRequest } from "@/api/client";
import { OfflineBanner } from "@/components/OfflineBanner";
import { Card, ErrorBanner, LabeledInput, LoadingState, PrimaryButton } from "@/components/UI";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";
import { ChatMessage, LearningMaterial, Subject } from "@/types/api";

const MODES = [
  { key: "tutor", label: "Tutor" },
  { key: "explain", label: "Explain" },
  { key: "examples", label: "Examples" },
  { key: "revision", label: "Revision" },
] as const;

const CHAT_CACHE_MS = 30_000;

const ChatBubble = React.memo(function ChatBubble({
  item,
  cited,
  styles,
}: {
  item: ChatMessage;
  cited: string[];
  styles: ReturnType<typeof createStyles>;
}) {
  const isUser = item.role === "user";
  return (
    <View style={[styles.bubble, isUser ? styles.userBubble : styles.assistantBubble]}>
      <Text style={[styles.bubbleText, isUser && { color: "#FFFFFF" }]}>{item.content}</Text>
      {!isUser && cited.length > 0 ? (
        <Text style={styles.sourceTag}>Sources: {cited.join(", ")}</Text>
      ) : null}
    </View>
  );
});

const ChatComposer = React.memo(function ChatComposer({
  sending,
  onSend,
  styles,
}: {
  sending: boolean;
  onSend: (text: string) => Promise<boolean>;
  styles: ReturnType<typeof createStyles>;
}) {
  const [prompt, setPrompt] = useState("");

  const handlePress = useCallback(async () => {
    const text = prompt.trim();
    if (!text || sending) return;
    const sent = await onSend(text);
    if (sent) {
      setPrompt("");
    }
  }, [onSend, prompt, sending]);

  return (
    <View style={styles.composer}>
      <View style={{ flex: 1 }}>
        <LabeledInput
          label="Ask a question"
          value={prompt}
          onChangeText={setPrompt}
          placeholder="Explain Newton's second law with an example..."
          multiline
          containerStyle={{ marginBottom: 0 }}
          style={{ minHeight: 46, maxHeight: 110 }}
        />
      </View>
      <PrimaryButton
        title="Ask"
        onPress={handlePress}
        loading={sending}
        style={styles.sendBtn}
      />
    </View>
  );
});

export function AIChatScreen() {
  const { colors } = useTheme();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [materialsCount, setMaterialsCount] = useState(0);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string | null>(null);
  const [mode, setMode] = useState<"tutor" | "explain" | "examples" | "revision">("tutor");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sourcesByMsgId, setSourcesByMsgId] = useState<Record<string, string[]>>({});
  const [ollamaModel, setOllamaModel] = useState("llama3.2");
  const [showAddNote, setShowAddNote] = useState(false);
  const [noteTitle, setNoteTitle] = useState("");
  const [noteBody, setNoteBody] = useState("");
  const [savingNote, setSavingNote] = useState(false);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlightRef = useRef(false);
  const lastFetchRef = useRef<number>(0);
  const listRef = useRef<FlatList<ChatMessage> | null>(null);

  const loadChat = useCallback(async (force = true) => {
    if (!force && lastFetchRef.current > 0 && Date.now() - lastFetchRef.current < CHAT_CACHE_MS) {
      return;
    }
    if (lastFetchRef.current === 0) setLoading(true);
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
      setMaterialsCount(mats.length);
      lastFetchRef.current = Date.now();
    } catch (err: any) {
      setError(err?.message || "Failed to load chat history");
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadChat(false);
    }, [loadChat])
  );

  const sendMessage = useCallback(
    async (text: string): Promise<boolean> => {
      if (!text || sending || inFlightRef.current) return false;
      inFlightRef.current = true;
      setSending(true);
      setError(null);
      try {
        const reply = await apiRequest<ChatMessage>("/chat/ask", {
          method: "POST",
          body: {
            message: text,
            subject_id: selectedSubjectId,
            mode,
          },
          timeoutMs: 185000,
        });
        if (reply.sources_used && reply.sources_used.length > 0) {
          setSourcesByMsgId((prev) => ({ ...prev, [reply.id]: reply.sources_used || [] }));
        }
        await loadChat(true);
        return true;
      } catch (err: any) {
        setError(err?.message || "Ollama AI Tutor could not respond");
        return false;
      } finally {
        inFlightRef.current = false;
        setSending(false);
      }
    },
    [loadChat, mode, selectedSubjectId, sending]
  );

  const saveStudyNote = async () => {
    if (noteTitle.trim().length < 2 || noteBody.trim().length < 10) {
      setError("Enter a title (>=2 chars) and study text (>=10 chars).");
      return;
    }
    setSavingNote(true);
    setError(null);
    try {
      await apiRequest<LearningMaterial>("/learning/materials", {
        method: "POST",
        body: {
          title: noteTitle.trim(),
          subject_id: selectedSubjectId,
          source_type: "study_material",
          content_text: noteBody.trim(),
        },
      });
      setNoteTitle("");
      setNoteBody("");
      setShowAddNote(false);
      await loadChat(true);
    } catch (err: any) {
      setError(err?.message || "Could not save study material");
    } finally {
      setSavingNote(false);
    }
  };

  const renderMessage: ListRenderItem<ChatMessage> = useCallback(
    ({ item }) => {
      const cited = sourcesByMsgId[item.id] || item.sources_used || [];
      return <ChatBubble item={item} cited={cited} styles={styles} />;
    },
    [sourcesByMsgId, styles]
  );

  const keyExtractor = useCallback((item: ChatMessage) => item.id, []);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <View style={styles.header}>
          <View style={styles.titleRow}>
            <Text style={styles.heading} numberOfLines={1} ellipsizeMode="tail">
              AI Tutor ({ollamaModel})
            </Text>
            <TouchableOpacity
              onPress={() => setShowAddNote((v) => !v)}
              style={styles.ragBtn}
            >
              <Text style={styles.ragBtnText}>
                {showAddNote ? "Close Notes" : `RAG Notes (${materialsCount})`}
              </Text>
            </TouchableOpacity>
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.chipScroll}>
            {MODES.map((m) => (
              <TouchableOpacity
                key={m.key}
                onPress={() => setMode(m.key)}
                style={[styles.chip, mode === m.key && styles.chipActive]}
              >
                <Text style={[styles.chipText, mode === m.key && styles.chipTextActive]}>
                  {m.label}
                </Text>
              </TouchableOpacity>
            ))}
            {subjects.map((s) => (
              <TouchableOpacity
                key={s.id}
                onPress={() =>
                  setSelectedSubjectId(selectedSubjectId === s.id ? null : s.id)
                }
                style={[
                  styles.chip,
                  selectedSubjectId === s.id && styles.chipSecondaryActive,
                ]}
              >
                <Text
                  style={[
                    styles.chipText,
                    selectedSubjectId === s.id && styles.chipTextActive,
                  ]}
                >
                  {s.name}
                </Text>
              </TouchableOpacity>
            ))}
          </ScrollView>
        </View>

        <View style={{ paddingHorizontal: spacing.md }}>
          <OfflineBanner />
          <ErrorBanner message={error} onRetry={() => loadChat(true)} />
          {showAddNote && (
            <Card>
              <LabeledInput
                label="Study Note Title (RAG)"
                value={noteTitle}
                onChangeText={setNoteTitle}
                placeholder="e.g., Chapter 4 Key Formulas"
              />
              <LabeledInput
                label="Content"
                value={noteBody}
                onChangeText={setNoteBody}
                placeholder="Paste study material or summary..."
                multiline
              />
              <PrimaryButton
                title="Save Note for AI RAG"
                variant="secondary"
                onPress={saveStudyNote}
                loading={savingNote}
              />
            </Card>
          )}
        </View>

        {loading && messages.length === 0 ? (
          <LoadingState label="Loading conversation..." />
        ) : (
          <FlatList
            ref={listRef}
            data={messages}
            keyExtractor={keyExtractor}
            renderItem={renderMessage}
            contentContainerStyle={styles.chatScroll}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
            initialNumToRender={12}
            maxToRenderPerBatch={10}
            windowSize={7}
            removeClippedSubviews={Platform.OS === "android"}
            ListEmptyComponent={
              <Card>
                <Text style={styles.emptyText}>
                  Ask your Ollama Llama tutor to explain concepts, work through examples, or answer questions grounded in your saved RAG notes.
                </Text>
              </Card>
            }
            ListFooterComponent={
              sending ? (
                <View style={[styles.bubble, styles.assistantBubble]}>
                  <Text style={styles.emptyText}>
                    Thinking with {ollamaModel} (first response may take ~30s while loading)...
                  </Text>
                </View>
              ) : null
            }
          />
        )}

        <ChatComposer sending={sending} onSend={sendMessage} styles={styles} />
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    safe: { flex: 1, backgroundColor: colors.bg },
    header: { paddingHorizontal: spacing.md, paddingTop: spacing.sm, paddingBottom: 8 },
    titleRow: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      gap: 8,
      marginBottom: 8,
    },
    heading: { flex: 1, fontSize: 20, fontWeight: "800", color: colors.text },
    ragBtn: {
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: 12,
      borderWidth: 1,
      borderColor: colors.accent,
      backgroundColor: colors.surfaceAlt,
    },
    ragBtnText: { fontSize: 12, fontWeight: "700", color: colors.accent },
    chipScroll: { flexDirection: "row", flexGrow: 0 },
    chip: {
      paddingHorizontal: 12,
      paddingVertical: 6,
      borderRadius: 16,
      borderWidth: 1,
      borderColor: colors.border,
      backgroundColor: colors.surface,
      marginRight: 8,
    },
    chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
    chipSecondaryActive: { backgroundColor: colors.accent, borderColor: colors.accent },
    chipText: { fontSize: 12, fontWeight: "600", color: colors.text },
    chipTextActive: { color: "#FFFFFF" },
    chatScroll: { padding: spacing.md, gap: 10, paddingBottom: spacing.lg },
    emptyText: { fontSize: 14, color: colors.textMuted, lineHeight: 20 },
    bubble: { padding: 12, borderRadius: 14, maxWidth: "88%" },
    userBubble: { alignSelf: "flex-end", backgroundColor: colors.primary },
    assistantBubble: {
      alignSelf: "flex-start",
      backgroundColor: colors.surface,
      borderWidth: 1,
      borderColor: colors.border,
    },
    bubbleText: { fontSize: 14, color: colors.text, lineHeight: 20 },
    sourceTag: { fontSize: 11, fontWeight: "600", color: colors.accent, marginTop: 6 },
    composer: {
      flexDirection: "row",
      alignItems: "flex-end",
      gap: 8,
      paddingHorizontal: spacing.md,
      paddingVertical: spacing.sm,
      backgroundColor: colors.surface,
      borderTopWidth: 1,
      borderTopColor: colors.border,
    },
    sendBtn: { paddingHorizontal: 18 },
  });
