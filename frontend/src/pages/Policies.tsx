import { useEffect, useState } from 'react';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Select } from "@/components/ui/select-native";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { api } from '../lib/api';

interface Policy {
  id: number;
  name: string;
  description: string;
  priority: number;
  enabled: boolean;
  action: string;
  conditions?: {
    category?: string | string[];
    min_confidence?: number;
    role?: string;
    department_id?: number;
  };
}

interface PoliciesProps {
  canEdit?: boolean;
}

export function Policies({ canEdit = false }: PoliciesProps) {
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);
  const [openEdit, setOpenEdit] = useState(false);
  const [selectedPolicy, setSelectedPolicy] = useState<Policy | null>(null);
  const [formData, setFormData] = useState({
    name: '',
    description: '',
    priority: 10,
    action: 'BLOCK',
    category: '',
    min_confidence: 0.7,
  });

  const fetchPolicies = async () => {
    try {
      const data = await api.getPolicies();
      setPolicies(data);
    } catch (err) {
      console.error('Failed to load policies', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPolicies();
  }, []);

  const buildConditions = () => {
    const conditions: Record<string, unknown> = {};
    const categories = formData.category
      .split(',')
      .map((value) => value.trim().toUpperCase())
      .filter(Boolean);
    if (categories.length === 1) {
      conditions.category = categories[0];
    } else if (categories.length > 1) {
      conditions.category = categories;
    }
    if (formData.min_confidence > 0) {
      conditions.min_confidence = formData.min_confidence;
    }
    return conditions;
  };

  const resetForm = () => {
    setFormData({
      name: '',
      description: '',
      priority: 10,
      action: 'BLOCK',
      category: '',
      min_confidence: 0.7,
    });
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createPolicy({
        name: formData.name,
        description: formData.description,
        priority: formData.priority,
        action: formData.action,
        conditions: buildConditions(),
        enabled: true,
      });
      setOpen(false);
      fetchPolicies();
      resetForm();
    } catch (err: any) {
      console.error('Failed to create policy', err);
      alert(err.message || 'Failed to create policy');
    }
  };

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPolicy) return;
    try {
      await api.updatePolicy(selectedPolicy.id, {
        name: formData.name,
        description: formData.description,
        priority: formData.priority,
        action: formData.action,
        conditions: buildConditions(),
      });
      setOpenEdit(false);
      setSelectedPolicy(null);
      fetchPolicies();
    } catch (err: any) {
      console.error('Failed to update policy', err);
      alert(err.message || 'Failed to update policy');
    }
  };

  const handleToggleEnabled = async (policy: Policy) => {
    try {
      await api.updatePolicy(policy.id, {
        enabled: !policy.enabled,
      });
      fetchPolicies();
    } catch (err: any) {
      console.error('Failed to toggle policy status', err);
      alert(err.message || 'Failed to update policy status');
    }
  };

  const handleDelete = async (id: number) => {
    if (!confirm('Are you sure you want to delete this policy?')) return;
    try {
      await api.deletePolicy(id);
      fetchPolicies();
    } catch (err: any) {
      console.error('Failed to delete policy', err);
      alert(err.message || 'Failed to delete policy');
    }
  };

  if (loading) return <div>Loading policies...</div>;

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <div>
          <h2 className="text-2xl font-bold tracking-tight">Policy Management</h2>
          <p className="text-sm text-muted-foreground">Define active gateway enforcement and routing policies.</p>
        </div>
        
        <div className="flex items-center space-x-2">
          {!canEdit && <Badge variant="secondary">Read-only</Badge>}
          <Button variant="outline" size="sm" onClick={fetchPolicies}>
            Refresh
          </Button>
          {canEdit && (
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogTrigger asChild>
              <Button>Create Policy</Button>
            </DialogTrigger>
            <DialogContent className="sm:max-w-[425px]">
              <DialogHeader>
                <DialogTitle>Create Policy</DialogTitle>
                <DialogDescription>
                  Add a new security policy.
                </DialogDescription>
              </DialogHeader>
              <form onSubmit={handleSubmit} className="space-y-4 pt-4">
                <div className="space-y-2">
                  <label className="text-sm font-medium">Name</label>
                  <Input 
                    required 
                    value={formData.name} 
                    onChange={(e: any) => setFormData({...formData, name: e.target.value})} 
                    placeholder="e.g. Block Sensitive API Keys"
                  />
                </div>
                <div className="space-y-2">
                  <label className="text-sm font-medium">Description</label>
                  <Textarea 
                    value={formData.description} 
                    onChange={(e: any) => setFormData({...formData, description: e.target.value})} 
                    placeholder="Description of the policy..."
                  />
                </div>
                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <label className="text-sm font-medium">Priority (higher runs first)</label>
                    <Input 
                      type="number" 
                      required 
                      value={formData.priority} 
                      onChange={(e: any) => setFormData({...formData, priority: parseInt(e.target.value) || 0})} 
                    />
                  </div>
                  <div className="space-y-2">
                    <label className="text-sm font-medium">Action</label>
                    <Select 
                      value={formData.action} 
                      onChange={(e: any) => setFormData({...formData, action: e.target.value})}
                    >
                      <option value="BLOCK">BLOCK</option>
                      <option value="SANITIZE">SANITIZE</option>
                      <option value="WARN">WARN</option>
                      <option value="REVIEW">REVIEW</option>
                      <option value="ALLOW">ALLOW</option>
                    </Select>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <label className="text-sm font-medium">Finding category (optional)</label>
                    <Input
                      value={formData.category}
                      onChange={(e: any) => setFormData({...formData, category: e.target.value})}
                      placeholder="e.g. PII, CREDENTIALS"
                    />
                  </div>
                  <div className="space-y-2">
                    <label className="text-sm font-medium">Minimum confidence</label>
                    <Input
                      type="number"
                      step="0.05"
                      min="0"
                      max="1"
                      value={formData.min_confidence}
                      onChange={(e: any) => setFormData({...formData, min_confidence: parseFloat(e.target.value) || 0})}
                    />
                  </div>
                </div>
                <p className="text-xs text-muted-foreground">
                  Leave both conditions empty to create an explicit catch-all policy.
                </p>
                <DialogFooter>
                  <Button type="submit">Save Policy</Button>
                </DialogFooter>
              </form>
            </DialogContent>
          </Dialog>
          )}
        </div>
      </div>

      {/* Edit Policy Dialog */}
      <Dialog open={openEdit} onOpenChange={setOpenEdit}>
        <DialogContent className="sm:max-w-[425px]">
          <DialogHeader>
            <DialogTitle>Edit Policy: {selectedPolicy?.name}</DialogTitle>
            <DialogDescription>
              Update security policy details and action.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleEditSubmit} className="space-y-4 pt-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">Name</label>
              <Input 
                required 
                value={formData.name} 
                onChange={(e: any) => setFormData({...formData, name: e.target.value})} 
              />
            </div>
            <div className="space-y-2">
              <label className="text-sm font-medium">Description</label>
              <Textarea 
                value={formData.description} 
                onChange={(e: any) => setFormData({...formData, description: e.target.value})} 
              />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <label className="text-sm font-medium">Priority (higher runs first)</label>
                <Input 
                  type="number" 
                  required 
                  value={formData.priority} 
                  onChange={(e: any) => setFormData({...formData, priority: parseInt(e.target.value) || 0})} 
                />
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium">Action</label>
                <Select 
                  value={formData.action} 
                  onChange={(e: any) => setFormData({...formData, action: e.target.value})}
                >
                  <option value="BLOCK">BLOCK</option>
                  <option value="SANITIZE">SANITIZE</option>
                  <option value="WARN">WARN</option>
                  <option value="REVIEW">REVIEW</option>
                  <option value="ALLOW">ALLOW</option>
                </Select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <label className="text-sm font-medium">Finding category (optional)</label>
                <Input
                  value={formData.category}
                  onChange={(e: any) => setFormData({...formData, category: e.target.value})}
                  placeholder="e.g. PII"
                />
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium">Minimum confidence</label>
                <Input
                  type="number"
                  step="0.05"
                  min="0"
                  max="1"
                  value={formData.min_confidence}
                  onChange={(e: any) => setFormData({...formData, min_confidence: parseFloat(e.target.value) || 0})}
                />
              </div>
            </div>
            <DialogFooter>
              <Button type="submit">Update Policy</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <div className="rounded-md border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-[100px]">Priority</TableHead>
              <TableHead>Name</TableHead>
              <TableHead>Conditions</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Action</TableHead>
              {canEdit && <TableHead className="text-right">Controls</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {policies.map((policy) => (
              <TableRow key={policy.id}>
                <TableCell className="font-medium">{policy.priority}</TableCell>
                <TableCell>
                  <p className="font-semibold">{policy.name}</p>
                  {policy.description && <p className="text-xs text-muted-foreground">{policy.description}</p>}
                </TableCell>
                <TableCell className="text-xs text-muted-foreground">
                  {policy.conditions && Object.keys(policy.conditions).length > 0
                    ? Object.entries(policy.conditions)
                        .map(([key, value]) => `${key}=${Array.isArray(value) ? value.join('|') : value}`)
                        .join(', ')
                    : 'Catch-all'}
                </TableCell>
                <TableCell>
                  {canEdit ? (
                  <button
                    onClick={() => handleToggleEnabled(policy)}
                    className="inline-flex cursor-pointer transition hover:opacity-80"
                    title="Click to toggle status"
                  >
                    <Badge variant={policy.enabled ? 'default' : 'secondary'}>
                      {policy.enabled ? 'Enabled (Active)' : 'Disabled (Paused)'}
                    </Badge>
                  </button>
                  ) : (
                    <Badge variant={policy.enabled ? 'default' : 'secondary'}>
                      {policy.enabled ? 'Enabled (Active)' : 'Disabled (Paused)'}
                    </Badge>
                  )}
                </TableCell>
                <TableCell>
                  <Badge variant={policy.action === 'BLOCK' ? 'destructive' : policy.action === 'SANITIZE' ? 'default' : policy.action === 'WARN' ? 'secondary' : 'outline'}>
                    {policy.action}
                  </Badge>
                </TableCell>
                {canEdit && (
                <TableCell className="text-right space-x-1">
                  <Button 
                    variant="ghost" 
                    size="sm" 
                    onClick={() => {
                      setSelectedPolicy(policy);
                      const category = policy.conditions?.category;
                      setFormData({
                        name: policy.name,
                        description: policy.description || '',
                        priority: policy.priority,
                        action: policy.action,
                        category: Array.isArray(category) ? category.join(', ') : (category || ''),
                        min_confidence: policy.conditions?.min_confidence ?? 0,
                      });
                      setOpenEdit(true);
                    }}
                  >
                    Edit
                  </Button>
                  <Button 
                    variant="ghost" 
                    size="sm" 
                    onClick={() => handleDelete(policy.id)} 
                    className="text-red-500 hover:text-red-700"
                  >
                    Delete
                  </Button>
                </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
