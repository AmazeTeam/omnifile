import * as React from "react";

import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";

interface ErrorBoundaryProps {
  children: React.ReactNode;
}

interface ErrorBoundaryState {
  error: Error | null;
}

/**
 * Top-level render-error catch. React error boundaries must be class
 * components -- there is no hook equivalent. Deliberately generic ("the
 * interface hit a problem"): feature code should catch and present its own
 * domain errors (a failed search, a disconnected backend) via ErrorState
 * directly rather than throwing up to here.
 */
export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error("[ErrorBoundary]", error, info.componentStack);
  }

  private reset = () => this.setState({ error: null });

  render() {
    if (!this.state.error) return this.props.children;

    return (
      <div className="flex min-h-svh items-center justify-center p-6">
        <ErrorState
          className="max-w-md"
          title="Something went wrong"
          description={this.state.error.message}
          action={
            <Button size="sm" onClick={this.reset}>
              Try again
            </Button>
          }
        />
      </div>
    );
  }
}
