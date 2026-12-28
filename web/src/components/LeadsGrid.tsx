"use client";

import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type Column,
  type ColumnDef,
  type PaginationState,
  type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useShell } from "@/components/AppShell";
import { LeadDrawer } from "@/components/LeadDrawer";
import { PageHeader } from "@/components/PageHeader";
import { ShellAlerts } from "@/components/ShellAlerts";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { getLeads, postDelete, postJob } from "@/lib/bridge-client";
import { copyQa, dash, emailCheck, uniqueLabels } from "@/lib/format";
import { OUTREACH_STATUSES } from "@/lib/outreach-status";
import { workingSheet } from "@/lib/sheets";
import { touchesFor } from "@/lib/touches";
import type { LeadRow, LeadsResponse } from "@/types/sheet";

const BASE_OUTREACH = ["Queued", "Needs Review", "Invalid Email", "Replied", "Closed", "Bounced"];

const EMAIL_FILTERS = ["All", "VALID", "INVALID", "pending"];
const QA_FILTERS = ["All", "PASS", "FAIL", "pending"];
const PAGE_SIZES = ["25", "50", "100"];

type ToolbarFilters = {
  search: string;
  outreach: string;
  research: string;
  email: string;
  qa: string;
};

const EMPTY_TOOLBAR: ToolbarFilters = {
  search: "",
  outreach: "All",
  research: "All",
  email: "All",
  qa: "All",
};

function statusVariant(status: string): "default" | "secondary" | "destructive" | "outline" {
  const key = status.toLowerCase();
  if (key.includes("invalid") || key.includes("bounce")) return "destructive";
  if (key.startsWith("scheduled")) return "default";
  if (key.startsWith("sent") || key.startsWith("replied") || key.startsWith("closed")) return "secondary";
  if (key.includes("review")) return "outline";
  return "outline";
}

function matchesOutreach(status: string, filter: string) {
  if (!filter || filter === "All") return true;
  const key = status.toLowerCase();
  if (filter === "Replied") return key.startsWith("replied");
  if (filter === "Closed") return key.startsWith("closed");
  return status === filter;
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
  className,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
  className?: string;
}) {
  return (
    <Select value={value} onValueChange={(next) => onChange(String(next))}>
      <SelectTrigger aria-label={label} className={className || "w-40 bg-background"}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((item) => (
          <SelectItem key={item} value={item}>
            {item}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function SortHeader({ column, label }: { column: Column<LeadRow, unknown>; label: string }) {
  const sorted = column.getIsSorted();
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className="-ml-2 h-7 px-2 font-medium"
      aria-label={`Sort by ${label}`}
      onClick={column.getToggleSortingHandler()}
    >
      {label}
      {sorted === "asc" ? <ArrowUp /> : sorted === "desc" ? <ArrowDown /> : <ArrowUpDown />}
    </Button>
  );
}

export function LeadsGrid() {
  const { sheet, locked, campaign } = useShell();
  const activeSheet = campaign === "international" ? "test" : sheet;
  const [data, setData] = useState<LeadsResponse | null>(null);
  const [toolbar, setToolbar] = useState<ToolbarFilters>(EMPTY_TOOLBAR);
  const [sorting, setSorting] = useState<SortingState>([]);
  const [pagination, setPagination] = useState<PaginationState>({ pageIndex: 0, pageSize: 25 });
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [active, setActive] = useState<LeadRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  async function refresh() {
    const payload = await getLeads(activeSheet, campaign);
    setData(payload);
    setActive((current) => (current ? payload.rows.find((row) => row.leadId === current.leadId) || null : null));
  }

  useEffect(() => {
    let cancelled = false;
    getLeads(activeSheet, campaign)
      .then((payload) => {
        if (!cancelled) {
          setData(payload);
          setPagination((current) => ({ ...current, pageIndex: 0 }));
        }
      })
      .catch((err: Error) => {
        if (!cancelled) toast.error(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [sheet, campaign]);

  const source = useMemo(() => data?.rows || [], [data]);
  const outreachOptions = useMemo(
    () => ["All", ...uniqueLabels([
      ...BASE_OUTREACH,
      ...touchesFor(campaign).map((touch) => `Scheduled - ${touch.label}`),
      ...touchesFor(campaign).map((touch) => `Sent - ${touch.label}`),
      ...source.map((row) => row.outreachStatus),
    ])],
    [source, campaign],
  );
  const researchOptions = useMemo(
    () => ["All", ...uniqueLabels(source.map((row) => row.researchStatus))],
    [source],
  );

  const columns = useMemo<ColumnDef<LeadRow>[]>(
    () => [
      {
        id: "select",
        header: ({ table }) => {
          const pageIds = table.getRowModel().rows.map((row) => row.original.leadId);
          const selectedCount = pageIds.filter((leadId) => selected[leadId]).length;
          return (
            <Checkbox
              aria-label="Select rows on this page"
              checked={pageIds.length > 0 && selectedCount === pageIds.length}
              indeterminate={selectedCount > 0 && selectedCount < pageIds.length}
              onCheckedChange={(value) =>
                setSelected((current) => {
                  const next = { ...current };
                  for (const leadId of pageIds) next[leadId] = value === true;
                  return next;
                })
              }
              onClick={(event) => event.stopPropagation()}
            />
          );
        },
        enableColumnFilter: false,
        enableSorting: false,
        cell: ({ row }) => (
          <Checkbox
            checked={!!selected[row.original.leadId]}
            onCheckedChange={(value) =>
              setSelected((current) => ({ ...current, [row.original.leadId]: value === true }))
            }
            onClick={(event) => event.stopPropagation()}
          />
        ),
      },
      {
        accessorKey: "leadId",
        header: ({ column }) => <SortHeader column={column} label="Lead ID" />,
        sortingFn: "alphanumeric",
        cell: ({ getValue }) => <span className="font-medium">{String(getValue() || "")}</span>,
      },
      {
        accessorKey: "researchStatus",
        header: ({ column }) => <SortHeader column={column} label="Research" />,
        cell: ({ getValue }) => <Badge variant="secondary">{dash(String(getValue() || ""))}</Badge>,
      },
      {
        accessorKey: "outreachStatus",
        header: ({ column }) => <SortHeader column={column} label="Outreach" />,
        cell: ({ getValue }) => {
          const value = String(getValue() || "");
          return <Badge variant={statusVariant(value)}>{dash(value)}</Badge>;
        },
      },
      {
        accessorKey: "assignedSender",
        header: ({ column }) => <SortHeader column={column} label="Sender" />,
        cell: ({ getValue }) => (
          <span className="block max-w-40 truncate" title={String(getValue() || "")}>
            {dash(String(getValue() || ""))}
          </span>
        ),
      },
      {
        accessorKey: "company",
        header: ({ column }) => <SortHeader column={column} label="Company" />,
        cell: ({ getValue }) => (
          <span className="block max-w-48 truncate" title={String(getValue() || "")}>
            {dash(String(getValue() || ""))}
          </span>
        ),
      },
      {
        accessorKey: "firstName",
        header: ({ column }) => <SortHeader column={column} label="Contact" />,
      },
      {
        accessorKey: "email",
        header: ({ column }) => <SortHeader column={column} label="Email" />,
        cell: ({ getValue }) => (
          <span className="block max-w-48 truncate" title={String(getValue() || "")}>
            {dash(String(getValue() || ""))}
          </span>
        ),
      },
      {
        accessorKey: "topic",
        header: ({ column }) => <SortHeader column={column} label="Topic" />,
      },
      {
        accessorKey: "nextAction",
        header: ({ column }) => <SortHeader column={column} label="Next" />,
        cell: ({ getValue }) => dash(String(getValue() || "")),
      },
      {
        accessorKey: "notes",
        header: ({ column }) => <SortHeader column={column} label="Notes" />,
        cell: ({ getValue }) => {
          const notes = String(getValue() || "");
          const email = emailCheck(notes);
          const qa = copyQa(notes);
          return (
            <div className="flex flex-wrap gap-1" title={notes}>
              <Badge variant={email === "INVALID" ? "destructive" : "secondary"}>Email {email}</Badge>
              <Badge variant={qa === "FAIL" ? "destructive" : "outline"}>QA {qa}</Badge>
            </div>
          );
        },
      },
    ],
    [selected],
  );

  const table = useReactTable({
    data: source,
    columns,
    state: { globalFilter: toolbar, sorting, pagination },
    onSortingChange: (updater) => {
      setSorting(updater);
      setPagination((current) => ({ ...current, pageIndex: 0 }));
    },
    onPaginationChange: setPagination,
    getCoreRowModel: getCoreRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    globalFilterFn: (row, _columnId, value) => {
      const filters = value as ToolbarFilters;
      const lead = row.original;
      const hay = `${lead.leadId} ${lead.company} ${lead.firstName} ${lead.email} ${lead.topic} ${lead.assignedSender} ${lead.notes}`.toLowerCase();
      if (filters.search && !hay.includes(filters.search.toLowerCase())) return false;
      if (!matchesOutreach(lead.outreachStatus, filters.outreach)) return false;
      if (filters.research !== "All" && lead.researchStatus !== filters.research) return false;
      if (filters.email !== "All" && emailCheck(lead.notes) !== filters.email) return false;
      if (filters.qa !== "All" && copyQa(lead.notes) !== filters.qa) return false;
      return true;
    },
  });

  const filteredRows = table.getSortedRowModel().rows;
  const visibleRows = table.getRowModel().rows;
  const visibleSelectedIds = filteredRows
    .map((row) => row.original.leadId)
    .filter((leadId) => selected[leadId]);
  const pageCount = Math.max(1, table.getPageCount());
  const pageStart = filteredRows.length === 0 ? 0 : pagination.pageIndex * pagination.pageSize + 1;
  const pageEnd = Math.min(filteredRows.length, (pagination.pageIndex + 1) * pagination.pageSize);

  function goToPage(page: number) {
    if (!Number.isFinite(page)) return;
    const next = Math.min(pageCount, Math.max(1, Math.trunc(page)));
    table.setPageIndex(next - 1);
  }
  const writeLocked = locked || (sheet !== workingSheet(campaign)) || data?.readOnly;
  const filtersActive =
    toolbar.search !== "" ||
    toolbar.outreach !== "All" ||
    toolbar.research !== "All" ||
    toolbar.email !== "All" ||
    toolbar.qa !== "All" ||
    sorting.length > 0;

  function clearFilters() {
    setToolbar(EMPTY_TOOLBAR);
    setSorting([]);
    setPagination((current) => ({ ...current, pageIndex: 0 }));
  }

  async function deleteSelected() {
    setBusy(true);
    try {
      const result = await postDelete(visibleSelectedIds, campaign);
      toast.success(result.notes.join(" "));
      setSelected({});
      setConfirmDelete(false);
      await refresh();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Delete failed");
    } finally {
      setBusy(false);
    }
  }

  async function run(job: "verify" | "assemble") {
    setBusy(true);
    try {
      const result = await postJob(job, { force: false, leadIds: visibleSelectedIds }, campaign);
      toast.success(result.notes.join(" "));
      await refresh();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Job failed");
    } finally {
      setBusy(false);
    }
  }

  const headerTitle: Record<string, string> = {
    select: "Select",
    leadId: "Lead ID",
    researchStatus: "Research Status",
    outreachStatus: "Outreach Status",
    assignedSender: "Assigned Sender Email",
    company: "Company Name",
    firstName: "Contact First Name",
    email: "Contact Email",
    topic: "Short Workflow Topic",
    nextAction: "Next Action Date",
    notes: "Notes",
  };

  const chips = [
    toolbar.search ? `Search: ${toolbar.search}` : "",
    toolbar.outreach !== "All" ? `Outreach: ${toolbar.outreach}` : "",
    toolbar.research !== "All" ? `Research: ${toolbar.research}` : "",
    toolbar.email !== "All" ? `Email: ${toolbar.email}` : "",
    toolbar.qa !== "All" ? `QA: ${toolbar.qa}` : "",
    ...sorting.map((item) => `${headerTitle[item.id] || item.id}: ${item.desc ? "Z–A" : "A–Z"}`),
  ].filter(Boolean);

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Leads"
        description="Inspect the tracker, change Outreach Status, verify queued rows, and assemble missing copy."
        chip={data ? `${filteredRows.length} of ${data.rows.length} rows` : "Loading"}
      />
      <ShellAlerts />
      <div className="flex flex-wrap items-end gap-2">
        <Input
          value={toolbar.search}
          onChange={(event) => {
            setToolbar((current) => ({ ...current, search: event.target.value }));
            setPagination((current) => ({ ...current, pageIndex: 0 }));
          }}
          placeholder="Search company, contact, Lead ID, topic, notes"
          className="max-w-xs bg-background"
        />
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          Outreach Status
          <FilterSelect
            label="Outreach Status"
            value={toolbar.outreach}
            options={outreachOptions}
            onChange={(value) => {
              setToolbar((current) => ({ ...current, outreach: value }));
              setPagination((current) => ({ ...current, pageIndex: 0 }));
            }}
            className="w-44 bg-background"
          />
        </div>
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          Research Status
          <FilterSelect
            label="Research Status"
            value={toolbar.research}
            options={researchOptions}
            onChange={(value) => {
              setToolbar((current) => ({ ...current, research: value }));
              setPagination((current) => ({ ...current, pageIndex: 0 }));
            }}
            className="w-36 bg-background"
          />
        </div>
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          Email check
          <FilterSelect
            label="Email check"
            value={toolbar.email}
            options={EMAIL_FILTERS}
            onChange={(value) => {
              setToolbar((current) => ({ ...current, email: value }));
              setPagination((current) => ({ ...current, pageIndex: 0 }));
            }}
            className="w-32 bg-background"
          />
        </div>
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          Copy QA
          <FilterSelect
            label="Copy QA"
            value={toolbar.qa}
            options={QA_FILTERS}
            onChange={(value) => {
              setToolbar((current) => ({ ...current, qa: value }));
              setPagination((current) => ({ ...current, pageIndex: 0 }));
            }}
            className="w-28 bg-background"
          />
        </div>
        <Button disabled={!!writeLocked || busy} onClick={() => run("verify")}>
          Verify Selected / Queued
        </Button>
        <Button variant="outline" disabled={!!writeLocked || busy} onClick={() => run("assemble")}>
          Assemble Missing
        </Button>
        <Button
          variant="destructive"
          disabled={!!writeLocked || busy || visibleSelectedIds.length === 0}
          onClick={() => setConfirmDelete(true)}
        >
          Delete selected
        </Button>
        {filtersActive ? (
          <Button variant="ghost" onClick={clearFilters}>
            Clear filters
          </Button>
        ) : null}
        <span className="pb-1 text-xs text-muted-foreground">{visibleSelectedIds.length} selected</span>
      </div>
      {chips.length > 0 ? (
        <div className="flex flex-wrap gap-1">
          {chips.map((chip) => (
            <Badge key={chip} variant="outline">
              {chip}
            </Badge>
          ))}
        </div>
      ) : null}
      <div className="max-h-[calc(100vh-18rem)] overflow-auto rounded-xl border bg-background">
        <Table className="min-w-[1280px]">
          <TableHeader className="sticky top-0 z-10 bg-background">
            {table.getHeaderGroups().map((group) => (
              <TableRow key={group.id}>
                {group.headers.map((header) => (
                  <TableHead
                    key={header.id}
                    title={headerTitle[header.column.id]}
                    className={
                      header.column.id === "select"
                        ? "sticky left-0 z-20 w-10 min-w-10 bg-background"
                        : header.column.id === "leadId"
                          ? "sticky left-10 z-20 bg-background"
                          : undefined
                    }
                  >
                    {header.isPlaceholder
                      ? null
                      : flexRender(header.column.columnDef.header, header.getContext())}
                  </TableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {visibleRows.length === 0 ? (
              <TableRow>
                <TableCell colSpan={columns.length} className="py-8 text-center text-muted-foreground">
                  {data ? "No leads match the current search or filters." : "Loading leads…"}
                </TableCell>
              </TableRow>
            ) : (
              visibleRows.map((row) => (
                <TableRow
                  key={row.id}
                  className="cursor-pointer"
                  data-state={selected[row.original.leadId] ? "selected" : undefined}
                  onClick={() => setActive(row.original)}
                >
                  {row.getVisibleCells().map((cell) => (
                    <TableCell
                      key={cell.id}
                      className={
                        cell.column.id === "select"
                          ? "sticky left-0 w-10 min-w-10 bg-background"
                          : cell.column.id === "leadId"
                            ? "sticky left-10 bg-background"
                            : undefined
                      }
                    >
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </TableCell>
                  ))}
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">
          {filteredRows.length === 0 ? "No rows" : `Showing ${pageStart}–${pageEnd} of ${filteredRows.length}`}
        </span>
        <div className="flex flex-wrap items-center gap-2">
          <FilterSelect
            label="Rows per page"
            value={String(pagination.pageSize)}
            options={PAGE_SIZES}
            onChange={(value) => setPagination({ pageIndex: 0, pageSize: Number(value) })}
            className="w-20 bg-background"
          />
          <Button
            variant="outline"
            size="sm"
            disabled={pagination.pageIndex <= 0}
            onClick={() => table.setPageIndex(0)}
          >
            First
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={pagination.pageIndex <= 0}
            onClick={() => table.previousPage()}
          >
            Previous
          </Button>
          <form
            className="flex items-center gap-1"
            onSubmit={(event) => {
              event.preventDefault();
              const field = new FormData(event.currentTarget).get("page");
              goToPage(Number(field));
            }}
          >
            <Input
              key={`${pagination.pageIndex}-${pageCount}`}
              name="page"
              aria-label="Go to page"
              inputMode="numeric"
              defaultValue={String(pagination.pageIndex + 1)}
              className="h-7 w-14 bg-background text-center"
            />
            <span className="text-xs text-muted-foreground">of {pageCount}</span>
            <Button type="submit" variant="outline" size="sm">
              Go
            </Button>
          </form>
          <Button
            variant="outline"
            size="sm"
            disabled={pagination.pageIndex + 1 >= pageCount}
            onClick={() => table.nextPage()}
          >
            Next
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={pagination.pageIndex + 1 >= pageCount}
            onClick={() => table.setPageIndex(pageCount - 1)}
          >
            Last
          </Button>
        </div>
      </div>
      <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete selected leads?</DialogTitle>
            <DialogDescription>
              This removes {visibleSelectedIds.length} {visibleSelectedIds.length === 1 ? "row" : "rows"} from the
              {campaign === "india" ? "live Client Leads status sheet" : "International Tracker"}. It cannot be undone here.
            </DialogDescription>
          </DialogHeader>
          <p className="text-sm">{visibleSelectedIds.join(", ")}</p>
          <DialogFooter>
            <Button variant="outline" disabled={busy} onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button variant="destructive" disabled={busy || visibleSelectedIds.length === 0} onClick={() => deleteSelected()}>
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <LeadDrawer
        lead={active}
        open={!!active}
        onOpenChange={(open) => !open && setActive(null)}
        locked={locked}
        readOnly={sheet !== workingSheet(campaign)}
        sheet={activeSheet}
        statusOptions={[...OUTREACH_STATUSES, ...source.map((row) => row.outreachStatus)]}
        onChanged={() => refresh()}
      />
    </div>
  );
}
