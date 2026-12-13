import * as React from "react";
import { cn } from "@/lib/utils";

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(({ className, ...props }, ref) => (
  <textarea ref={ref} className={cn("flex w-full border px-3 py-2 text-sm outline-none disabled:opacity-50", className)} {...props} />
));
Textarea.displayName = "Textarea";
