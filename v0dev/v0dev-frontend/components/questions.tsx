"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import type { Question } from "@/lib/api";
import { cn } from "@/lib/utils";

export function Questions({ questions, sending, onSend }: { questions: Question[]; sending: boolean; onSend: (answers: Record<string, string>) => void }) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const answered = Object.values(answers).some(Boolean);

  return (
    <div className="scroll-thin h-full overflow-y-auto">
      <form
        className="mx-auto flex min-h-full w-full max-w-[560px] flex-col justify-center gap-8 px-5 py-8"
        onSubmit={(event) => {
          event.preventDefault();
          onSend(answers);
        }}
      >
        {questions.map((question) => (
          <fieldset key={question.id}>
            <legend className="mb-3 text-base font-medium text-balance">{question.question}</legend>
            <div className="flex flex-wrap gap-2">
              {question.options.map((option) => {
                const selected = answers[question.id] === option;
                return (
                  <button
                    key={option}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => setAnswers((previous) => ({ ...previous, [question.id]: selected ? "" : option }))}
                    className={cn(
                      "rounded-2xl px-3.5 py-2 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                      selected ? "bg-foreground text-background" : "bg-raised hover:bg-[#2b2b2b]",
                    )}
                  >
                    {option}
                  </button>
                );
              })}
            </div>
          </fieldset>
        ))}
        <Button type="submit" size="xl" className="self-start" loading={sending}>
          {answered ? "Build it" : "Skip and build"}
        </Button>
      </form>
    </div>
  );
}
