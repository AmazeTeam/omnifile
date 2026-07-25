import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCloudAccount } from "@/features/settings/hooks/use-cloud-account";
import { cloudLoginUrl } from "@/lib/api/real-cloud-account";

/**
 * Sign-in/out + current account, cloud mode only. Google's OAuth flow is a
 * full-page redirect, not a fetch call -- "Sign in" is a real link
 * (window.location assignment), not a button that awaits a promise.
 */
export function AccountStatus() {
  const { account, isLoading, signOut } = useCloudAccount();

  if (isLoading) {
    return <Skeleton className="h-16 w-full rounded-lg" />;
  }

  if (!account) {
    return (
      <div className="rounded-lg border border-border/60 px-4 py-3">
        <p className="text-sm font-medium text-foreground">Not signed in</p>
        <p className="mb-3 text-sm text-muted-foreground">
          Sign in with Google to connect a Drive folder and use cloud Search/Ask.
        </p>
        <Button size="sm" asChild>
          <a href={cloudLoginUrl()}>Sign in with Google</a>
        </Button>
      </div>
    );
  }

  return (
    <div className="flex items-center justify-between rounded-lg border border-border/60 px-4 py-3">
      <div className="flex items-center gap-3">
        {account.picture && (
          <img src={account.picture} alt="" className="size-8 rounded-full" aria-hidden="true" />
        )}
        <div>
          <p className="text-sm font-medium text-foreground">{account.name ?? account.email}</p>
          <p className="text-sm text-muted-foreground">{account.email}</p>
        </div>
      </div>
      <Button size="sm" variant="outline" onClick={() => void signOut()}>
        Sign out
      </Button>
    </div>
  );
}
