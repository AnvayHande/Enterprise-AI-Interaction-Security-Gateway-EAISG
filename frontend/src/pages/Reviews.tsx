import { useEffect, useState } from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { AlertCircle, CheckCircle2, ClipboardCheck, RefreshCw, XCircle } from 'lucide-react';
import { api } from '../lib/api';

interface PendingReview {
  id: number;
  user_id: number;
  risk_score: number;
  created_at: string;
}

interface Appeal {
  id: number;
  request_id: number;
  username: string;
  reason: string;
  status: string;
  reviewer_id: number | null;
  created_at: string;
}

export function Reviews() {
  const [pending, setPending] = useState<PendingReview[]>([]);
  const [appeals, setAppeals] = useState<Appeal[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [pendingData, appealData] = await Promise.all([
        api.getPendingReviews(),
        api.getAppeals(),
      ]);
      setPending(pendingData);
      setAppeals(appealData);
    } catch (err: any) {
      setError(err?.message || 'Failed to load the review queue.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const decideReview = async (requestId: number, action: 'ALLOW' | 'BLOCK') => {
    const reason = window.prompt(
      `Optional reason for ${action === 'ALLOW' ? 'approving' : 'rejecting'} this request:`,
      '',
    );
    if (reason === null) return;

    setBusyId(`review-${requestId}`);
    try {
      await api.decideReview(requestId, action, reason || undefined);
      await load();
    } catch (err: any) {
      setError(err?.message || 'Failed to record the review decision.');
    } finally {
      setBusyId(null);
    }
  };

  const resolveAppeal = async (appealId: number, decision: 'APPROVED' | 'REJECTED') => {
    const reason = window.prompt(
      `Optional reason for ${decision === 'APPROVED' ? 'approving' : 'rejecting'} this appeal:`,
      '',
    );
    if (reason === null) return;

    setBusyId(`appeal-${appealId}`);
    try {
      await api.resolveAppeal(appealId, decision, reason || undefined);
      await load();
    } catch (err: any) {
      setError(err?.message || 'Failed to resolve the appeal.');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row justify-between sm:items-center gap-3">
        <div>
          <h2 className="text-2xl font-bold tracking-tight flex items-center gap-2">
            <ClipboardCheck className="w-6 h-6 text-primary" />
            Reviews & Appeals
          </h2>
          <p className="text-sm text-muted-foreground">
            Prompts held by policy and employee appeals that need an analyst decision.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={load} disabled={loading}>
          <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </Button>
      </div>

      {error && (
        <div className="flex items-center gap-2 text-sm text-destructive bg-destructive/10 border border-destructive/20 rounded-lg px-3 py-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          {error}
        </div>
      )}

      <Tabs defaultValue="pending" className="space-y-4">
        <TabsList>
          <TabsTrigger value="pending">Pending Reviews ({pending.length})</TabsTrigger>
          <TabsTrigger value="appeals">Appeals ({appeals.length})</TabsTrigger>
        </TabsList>

        <TabsContent value="pending">
          <Card>
            <CardHeader>
              <CardTitle>Held Requests</CardTitle>
              <CardDescription>
                Content is not retained. Approving a request records the decision; the
                employee must resubmit the prompt.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="rounded-md border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Request</TableHead>
                      <TableHead>User</TableHead>
                      <TableHead>Risk</TableHead>
                      <TableHead>Submitted</TableHead>
                      <TableHead className="text-right">Decision</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {pending.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={5} className="text-center py-6 text-muted-foreground">
                          No requests are waiting for review.
                        </TableCell>
                      </TableRow>
                    ) : (
                      pending.map((item) => (
                        <TableRow key={item.id}>
                          <TableCell className="font-medium">#{item.id}</TableCell>
                          <TableCell>User #{item.user_id}</TableCell>
                          <TableCell>{(item.risk_score ?? 0).toFixed(2)}</TableCell>
                          <TableCell>{new Date(item.created_at).toLocaleString()}</TableCell>
                          <TableCell className="text-right space-x-1">
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busyId === `review-${item.id}`}
                              onClick={() => decideReview(item.id, 'ALLOW')}
                            >
                              <CheckCircle2 className="w-3.5 h-3.5 mr-1" /> Approve
                            </Button>
                            <Button
                              size="sm"
                              variant="destructive"
                              disabled={busyId === `review-${item.id}`}
                              onClick={() => decideReview(item.id, 'BLOCK')}
                            >
                              <XCircle className="w-3.5 h-3.5 mr-1" /> Reject
                            </Button>
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="appeals">
          <Card>
            <CardHeader>
              <CardTitle>Blocked-Request Appeals</CardTitle>
              <CardDescription>
                Approving an appeal marks the original request as allowed. The employee
                must still resubmit the content.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="rounded-md border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Appeal</TableHead>
                      <TableHead>Request</TableHead>
                      <TableHead>User</TableHead>
                      <TableHead>Reason</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Decision</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {appeals.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={6} className="text-center py-6 text-muted-foreground">
                          No appeals have been submitted.
                        </TableCell>
                      </TableRow>
                    ) : (
                      appeals.map((appeal) => (
                        <TableRow key={appeal.id}>
                          <TableCell className="font-medium">#{appeal.id}</TableCell>
                          <TableCell>#{appeal.request_id}</TableCell>
                          <TableCell>{appeal.username}</TableCell>
                          <TableCell className="max-w-[320px] truncate" title={appeal.reason}>
                            {appeal.reason}
                          </TableCell>
                          <TableCell>
                            <Badge variant={appeal.status === 'PENDING' ? 'secondary' : 'outline'}>
                              {appeal.status}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-right space-x-1">
                            {appeal.status === 'PENDING' ? (
                              <>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  disabled={busyId === `appeal-${appeal.id}`}
                                  onClick={() => resolveAppeal(appeal.id, 'APPROVED')}
                                >
                                  <CheckCircle2 className="w-3.5 h-3.5 mr-1" /> Approve
                                </Button>
                                <Button
                                  size="sm"
                                  variant="destructive"
                                  disabled={busyId === `appeal-${appeal.id}`}
                                  onClick={() => resolveAppeal(appeal.id, 'REJECTED')}
                                >
                                  <XCircle className="w-3.5 h-3.5 mr-1" /> Reject
                                </Button>
                              </>
                            ) : (
                              <span className="text-xs text-muted-foreground">Resolved</span>
                            )}
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
