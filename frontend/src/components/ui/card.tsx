import * as React from "react";
import { cn } from "@/lib/utils";

type DivProps = React.HTMLAttributes<HTMLDivElement>;
export const Card = ({ className, ...props }: DivProps) => <div className={cn("border", className)} {...props} />;
export const CardHeader = ({ className, ...props }: DivProps) => <div className={cn("flex flex-col", className)} {...props} />;
export const CardTitle = ({ className, ...props }: DivProps) => <div className={cn("font-semibold leading-none", className)} {...props} />;
export const CardDescription = ({ className, ...props }: DivProps) => <div className={cn("text-sm", className)} {...props} />;
export const CardContent = ({ className, ...props }: DivProps) => <div className={cn(className)} {...props} />;
