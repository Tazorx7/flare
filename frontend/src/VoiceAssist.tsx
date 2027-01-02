import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Clipboard, Link2, Mic, Send, Sparkles, Square, Volume2 } from 'lucide-react'
import {
  askAssist,
  getScribeToken,
  getVoiceStatus,
  speakText,
  type AssistMode,
  type IncidentDetail,
  type VoiceStatus,
} from './api'
import {
  Conversation,
  ConversationContent,
  ConversationEmptyState,
} from './components/elevenlabs-ui/conversation'
import {
  SpeechInput,
  SpeechInputCancelButton,
  SpeechInputPreview,
  SpeechInputRecordButton,
} from './components/elevenlabs-ui/speech-input'
import { CommitStrategy } from './components/elevenlabs-ui/use-scribe'

interface VoiceAssistProps {
  incident: IncidentDetail
  onInsertNote: (text: string) => void
}

interface Message {
  id: string
  role: 'reviewer' | 'assistant'
  text: string
}

export default function VoiceAssist({ incident, onInsertNote }: VoiceAssistProps) {
  const [status, setStatus] = useState<VoiceStatus | null>(null)
  const [statusError, setStatusError] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState<AssistMode | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [speakEnabled, setSpeakEnabled] = useState(true)
  const [speakingId, setSpeakingId] = useState<string | null>(null)

  const messageIdRef = useRef(0)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const audioUrlRef = useRef<string | null>(null)
  const speakRequestRef = useRef(0)

  const voiceReady = status?.enabled === true

  const microphone = useMemo(
    () => ({
      echoCancellation: true,
      noiseSuppression: true,
      workletPaths: {
        scribeAudioProcessor: `${import.meta.env.BASE_URL}elevenlabs-worklets/scribeAudioProcessor.js`,
      },
    }),
    [],
  )

  const stopAudio = useCallback(() => {
    speakRequestRef.current += 1
    const audio = audioRef.current
    if (audio) {
      audio.onended = null
      audio.onerror = null
      audio.pause()
      audioRef.current = null
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current)
      audioUrlRef.current = null
    }
    setSpeakingId(null)
  }, [])

  useEffect(() => {
    return () => stopAudio()
  }, [stopAudio])

  useEffect(() => {
    let active = true
    getVoiceStatus()
      .then((value) => {
        if (active) setStatus(value)
      })
      .catch((err) => {
        if (active) {
          setStatusError(err instanceof Error ? err.message : 'Could not check voice availability.')
        }
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    setMessages([])
    setQuestion('')
    setError(null)
    setStatusError(null)
    stopAudio()
  }, [incident.id, stopAudio])

  const playAnswer = useCallback(
    async (id: string, text: string) => {
      if (!voiceReady) return
      stopAudio()
      const requestId = speakRequestRef.current + 1
      speakRequestRef.current = requestId
      setSpeakingId(id)
      setError(null)
      try {
        const blob = await speakText(text)
        if (requestId !== speakRequestRef.current) return
        const url = URL.createObjectURL(blob)
        audioUrlRef.current = url
        const audio = new Audio(url)
        audioRef.current = audio
        audio.onended = () => stopAudio()
        audio.onerror = () => {
          stopAudio()
          setError('Could not play the spoken answer.')
        }
        await audio.play()
      } catch (err) {
        if (requestId !== speakRequestRef.current) return
        stopAudio()
        setError(err instanceof Error ? err.message : 'Could not play the spoken answer.')
      }
    },
    [stopAudio, voiceReady],
  )

  async function runAssist(mode: AssistMode, rawQuestion?: string) {
    const trimmed = (rawQuestion ?? '').trim()
    if (mode === 'question' && !trimmed) {
      setError('Type a question or use the microphone.')
      return
    }
    setBusy(mode)
    setError(null)
    const label =
      mode === 'question' ? trimmed : mode === 'summary' ? 'Summarize this report' : 'Check related reports'
    const userMessage: Message = {
      id: `m${++messageIdRef.current}`,
      role: 'reviewer',
      text: label,
    }
    setMessages((prev) => [...prev, userMessage])
    if (mode === 'question') setQuestion('')
    try {
      const answer = await askAssist(
        incident.id,
        mode,
        mode === 'question' ? trimmed : undefined,
      )
      const answerMessage: Message = {
        id: `m${++messageIdRef.current}`,
        role: 'assistant',
        text: answer,
      }
      setMessages((prev) => [...prev, answerMessage])
      if (voiceReady && speakEnabled) void playAnswer(answerMessage.id, answer)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Siren could not answer right now.')
    } finally {
      setBusy(null)
    }
  }

  function handleAsk(event: FormEvent) {
    event.preventDefault()
    void runAssist('question', question)
  }

  function handleSpeechError(err: Error | Event) {
    setError(err instanceof Error ? err.message : 'Microphone unavailable.')
  }

  const speechProps = {
    getToken: getScribeToken,
    modelId: status?.stt_model || 'scribe_v2_realtime',
    commitStrategy: CommitStrategy.VAD,
    microphone,
    onError: handleSpeechError,
  }

  return (
    <section className="voice-assist" aria-label="Voice assist">
      <div className="voice-assist-head">
        <div className="voice-assist-title">
          <span className="eyebrow">Voice assist</span>
          <span className="muted small">{status?.voice || 'Siren'} · grounded in this report</span>
        </div>
        <label className="voice-assist-toggle">
          <input
            type="checkbox"
            checked={speakEnabled}
            onChange={(e) => setSpeakEnabled(e.target.checked)}
            disabled={!voiceReady}
          />
          Speak answers
        </label>
      </div>

      {status && !status.enabled && (
        <div className="notice warn voice-notice">
          Voice input and spoken replies are off until <code>ELEVENLABS_API_KEY</code> is
          configured on the server. Text questions, summaries and correlations still work.
        </div>
      )}
      {statusError && <div className="error-banner">{statusError}</div>}
      {error && <div className="error-banner">{error}</div>}

      <div className="voice-messages">
        <Conversation className="voice-conversation">
          <ConversationContent className="voice-conversation-content">
            {messages.length === 0 ? (
              <ConversationEmptyState
                className="voice-empty"
                icon={<Mic size={22} aria-hidden="true" />}
                title="Ask Siren about this report"
                description="Summarize, check related reports, or ask a question. Answers stay grounded in this report."
              />
            ) : (
              messages.map((message) => (
                <div key={message.id} className={`voice-msg ${message.role}`}>
                  <p>{message.text}</p>
                  {message.role === 'assistant' && (
                    <div className="voice-msg-actions">
                      <button
                        type="button"
                        className="voice-mini"
                        onClick={() =>
                          speakingId === message.id
                            ? stopAudio()
                            : void playAnswer(message.id, message.text)
                        }
                        disabled={!voiceReady}
                        title={
                          voiceReady ? 'Play spoken answer' : 'Spoken playback needs ELEVENLABS_API_KEY'
                        }
                      >
                        {speakingId === message.id ? (
                          <>
                            <Square size={12} aria-hidden="true" /> Stop
                          </>
                        ) : (
                          <>
                            <Volume2 size={12} aria-hidden="true" /> Play
                          </>
                        )}
                      </button>
                      <button
                        type="button"
                        className="voice-mini"
                        onClick={() => onInsertNote(message.text)}
                      >
                        <Clipboard size={12} aria-hidden="true" /> Insert into note
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
            {busy && <div className="voice-msg assistant voice-thinking">Thinking…</div>}
          </ConversationContent>
        </Conversation>
      </div>

      <div className="voice-assist-tools">
        <button
          type="button"
          className="ghost voice-action"
          onClick={() => void runAssist('summary')}
          disabled={busy !== null}
        >
          <Sparkles size={14} aria-hidden="true" /> Summarize
        </button>
        <button
          type="button"
          className="ghost voice-action"
          onClick={() => void runAssist('correlate')}
          disabled={busy !== null}
        >
          <Link2 size={14} aria-hidden="true" /> Correlate
        </button>
      </div>

      <form className="voice-ask-row" onSubmit={handleAsk}>
        <input
          aria-label="Ask a question about this report"
          placeholder="Ask about this report…"
          value={question}
          maxLength={500}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <SpeechInput
          {...speechProps}
          onChange={(data) => setQuestion(data.transcript)}
          onStop={(data) => {
            const text = data.transcript.trim()
            if (text) setQuestion(text)
          }}
        >
          <SpeechInputRecordButton
            disabled={!voiceReady}
            title={
              voiceReady
                ? 'Ask by voice'
                : 'Voice input needs ELEVENLABS_API_KEY on the server'
            }
            aria-label="Ask Siren by voice"
          />
          <SpeechInputPreview placeholder="Listening…" />
          <SpeechInputCancelButton aria-label="Cancel question dictation" />
        </SpeechInput>
        <button className="primary voice-send" type="submit" disabled={busy !== null || !question.trim()}>
          <Send size={14} aria-hidden="true" /> Ask
        </button>
      </form>

      <div className="voice-note-row">
        <SpeechInput
          {...speechProps}
          onStop={(data) => {
            const text = data.transcript.trim()
            if (text) onInsertNote(text)
          }}
        >
          <SpeechInputRecordButton
            disabled={!voiceReady}
            title={
              voiceReady ? 'Dictate a review note' : 'Note dictation needs ELEVENLABS_API_KEY'
            }
            aria-label="Dictate review note"
          />
          <SpeechInputPreview placeholder="Dictating…" />
          <SpeechInputCancelButton aria-label="Cancel note dictation" />
        </SpeechInput>
        <span>
          {voiceReady
            ? 'Dictate a review note — it appends to the note field below.'
            : 'Note dictation needs ELEVENLABS_API_KEY.'}
        </span>
      </div>

      <p className="muted small voice-safety">
        Siren answers only from this report. It never verifies or rejects a report — you make the
        decision.
      </p>
    </section>
  )
}
