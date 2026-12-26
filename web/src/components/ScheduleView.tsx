"use client";

import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from "@tanstack/react-table";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useShell } from "@/components/AppShell";
import { PageHeader } from "@/components/PageHeader";
import { ScheduleCopyDrawer } from "@/components/ScheduleCopyDrawer";
import { ShellAlerts } from "@/components/ShellAlerts";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { getLeads, getToday } from "@/lib/bridge-client";
import { dash } from "@/lib/format";
import {
  abbreviateMailbox,
  formatDay,
  groupByDate,
  mailboxCapacity,
  nextDueDay,
  scheduleKpis,
  scheduledLeads,
  todayIst,
  touchMixLine,
  unscheduledQueued,
  weekStrips,
  type NextTouch,
  type ScheduledLead,
} from "@/lib/schedule";
import type { LeadsResponse, TodayStatus } from "@/types/sheet";

type TouchFilter = "All" | NextTouch;

export function ScheduleView() {
  const { sheet } = useShell();
  const [data, setData] = useState<LeadsResponse | null>(null);
  const [todayStatus, setTodayStatus] = useState<TodayStatus | null>(null);
  const [selectedDate, setSelectedDate] = useState("");
  const [touchFilter, setTouchFilter] = useState<TouchFilter>("All");
  const [mailboxFilter, setMailboxFilter] = useState("All");
  const [mailboxOpen, setMailboxOpen] = useState(false);
  const [hideEmptyWeeks, setHideEmptyWeeks] = useState(false);
  const [dayOpen, setDayOpen] = useState(false);
  const [active, setActive] = useState<ScheduledLead | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getLeads(sheet), getToday()])
      .then(([payload, todayPayload]) => {
        if (!cancelled) {
          setData(payload);
          setTodayStatus(todayPayload);
          setSelectedDate("");
          setTouchFilter("All");
          setMailboxFilter("All");
          setMailboxOpen(false);
          setDayOpen(false);
        }
      })
      .catch((err: Error) => {
        if (!cancelled) toast.error(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [sheet]);

  const today = todayIst();
  const rows = useMemo(() => data?.rows || [], [data]);
  const scheduled = useMemo(() => scheduledLeads(rows), [rows]);
  const groups = useMemo(() => groupByDate(scheduled), [scheduled]);
  const overdue = useMemo(() => groups.filter((group) => group.date < today), [groups, today]);
  const upcoming = useMemo(() => groups.filter((group) => group.date >= today), [groups, today]);
  const capacity = mailboxCapacity((todayStatus?.mailboxes || []).map((box) => box.dailyCap));
  const kpis = useMemo(() => scheduleKpis(groups, capacity), [groups, capacity]);
  const weeks = useMemo(() => weekStrips(today, groups), [today, groups]);
  const visibleWeeks = useMemo(
    () => (hideEmptyWeeks ? weeks.filter((week) => week.days.some((day) => day.count > 0)) : weeks),
    [hideEmptyWeeks, weeks],
  );
  const waiting = unscheduledQueued(rows);
  const activeDate = selectedDate || upcoming[0]?.date || overdue[0]?.date || today;
  const selectedRows = useMemo(
    () => scheduled.filter((row) => row.scheduleDate === activeDate),
    [scheduled, activeDate],
  );
  const selectedGroup = groups.find((group) => group.date === activeDate);
  const dayMailboxes = useMemo(
    () => Array.from(new Set(selectedRows.map((row) => row.assignedSender.trim()).filter(Boolean))).sort(),
    [selectedRows],
  );
  const filteredRows = useMemo(
    () =>
      selectedRows.filter((row) => {
        if (touchFilter !== "All" && row.nextTouch !== touchFilter) return false;
        if (mailboxFilter !== "All" && row.assignedSender !== mailboxFilter) return false;
        return true;
      }),
    [selectedRows, touchFilter, mailboxFilter],
  );

  const columns = useMemo<ColumnDef<ScheduledLead>[]>(
    () => [
      {
        accessorKey: "leadId",
        header: "Lead ID",
        cell: ({ getValue }) => <span className="font-medium">{String(getValue() || "")}</span>,
      },
      {
        accessorKey: "company",
        header: "Company",
        cell: ({ row }) => (
          <div className="min-w-40">
            <p>{dash(row.original.company)}</p>
            <p className={`text-xs ${row.original.firstName.trim() ? "text-muted-foreground" : "text-muted-foreground/70"}`}>
              {row.original.firstName.trim() || "No name"}
            </p>
          </div>
        ),
      },
      {
        accessorKey: "assignedSender",
        header: "Mailbox",
        cell: ({ getValue }) => {
          const email = String(getValue() || "");
          return (
            <span className="block max-w-36 truncate" title={email}>
              {abbreviateMailbox(email)}
            </span>
          );
        },
      },
      {
        accessorKey: "outreachStatus",
        header: "Status",
        cell: ({ getValue }) => <Badge variant="secondary">{dash(String(getValue() || ""))}</Badge>,
      },
      { accessorKey: "nextTouch", header: "Next touch" },
      {
        accessorKey: "dueDate",
        header: "Next Action Date",
        cell: ({ row }) => (
          <span title={row.original.scheduleDate !== row.original.dueDate ? `Scheduled ${row.original.scheduleDate}` : undefined}>
            {row.original.dueDate}
          </span>
        ),
      },
    ],
    [],
  );

  const table = useReactTable({
    data: filteredRows,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getRowId: (row) => row.leadId,
  });

  function selectDate(date: string) {
    setSelectedDate(date);
    setTouchFilter("All");
    setMailboxFilter("All");
    setMailboxOpen(false);
    setDayOpen(true);
  }

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Schedule"
        description="Upcoming follow-ups on weekdays. Saturday and Sunday dates roll to Monday. This page does not send."
        chip={data ? `${scheduled.length} scheduled` : "Loading"}
      />
      <ShellAlerts />
      {sheet === "test" && waiting > 0 ? (
        <p className="text-sm text-muted-foreground">
          {waiting} queued row{waiting === 1 ? "" : "s"} on the test sheet {waiting === 1 ? "has" : "have"} no Next
          Action Date. Those rows wait on Today, not on a future day.
        </p>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Card size="sm">
          <CardHeader>
            <CardDescription>Mon–Fri Due</CardDescription>
            <CardTitle className="text-2xl">{data ? kpis.weekdayDue : "—"}</CardTitle>
          </CardHeader>
        </Card>
        <Card size="sm">
          <CardHeader>
            <CardDescription>Rolled from weekend</CardDescription>
            <CardTitle className="text-2xl">{data ? kpis.weekendDue : "—"}</CardTitle>
          </CardHeader>
        </Card>
        <Card size="sm">
          <CardHeader>
            <CardDescription>Touch Mix</CardDescription>
            <CardTitle className="text-2xl">
              {data ? `${kpis.day4} / ${kpis.day8} / ${kpis.day14}` : "—"}
            </CardTitle>
            <CardDescription>Day 4 / Day 8 / Day 14</CardDescription>
          </CardHeader>
        </Card>
        <button
          type="button"
          className="text-left"
          disabled={!kpis.firstOverCap}
          onClick={() => kpis.firstOverCap && selectDate(kpis.firstOverCap)}
        >
          <Card size="sm" className={kpis.capWarnings ? "ring-destructive/40" : undefined}>
            <CardHeader>
              <CardDescription>Cap Warnings</CardDescription>
              <CardTitle className="text-2xl">{data && todayStatus ? kpis.capWarnings : "—"}</CardTitle>
              <CardDescription>
                {capacity ? `${capacity}/day across mailboxes` : "Mailbox capacity"}
              </CardDescription>
            </CardHeader>
          </Card>
        </button>
      </div>
      {overdue.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {overdue.map((group) => (
            <Button
              key={group.date}
              variant={dayOpen && selectedDate === group.date ? "default" : "outline"}
              size="sm"
              onClick={() => selectDate(group.date)}
            >
              Overdue {formatDay(group.date)} · {group.rows.length}
            </Button>
          ))}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">Week view</p>
        <Button variant={hideEmptyWeeks ? "default" : "outline"} size="sm" onClick={() => setHideEmptyWeeks((value) => !value)}>
          Hide empty weeks
        </Button>
      </div>
      <div className="grid gap-3">
        {visibleWeeks.map((week) => (
          <Card key={week.start} size="sm">
            <CardHeader>
              <CardTitle>{week.label}</CardTitle>
              <CardDescription>
                {formatDay(week.days[0].date)} – {formatDay(week.days[4].date)}
              </CardDescription>
            </CardHeader>
            <CardContent className="grid grid-cols-5 gap-1.5">
              {week.days.map((day) => (
                <button
                  key={day.date}
                  type="button"
                  onClick={() => selectDate(day.date)}
                  className={`rounded-md border px-1.5 py-1.5 text-left ${
                    dayOpen && activeDate === day.date ? "border-foreground bg-muted" : "bg-background"
                  }`}
                >
                  <p className="text-[11px] leading-none">{day.weekday}</p>
                  <p className="text-sm font-medium">
                    {day.day} {day.month}
                  </p>
                  <p className="text-[11px] text-muted-foreground">{day.count} due</p>
                  <p className="truncate text-[11px] text-muted-foreground">{touchMixLine(day) || "—"}</p>
                </button>
              ))}
            </CardContent>
          </Card>
        ))}
      </div>
      <Dialog open={dayOpen} onOpenChange={setDayOpen}>
        <DialogContent className="max-h-[85vh] overflow-hidden sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle>{formatDay(activeDate)}</DialogTitle>
            <DialogDescription>
              {selectedGroup
                ? `${filteredRows.length} of ${selectedRows.length} follow-up${selectedRows.length === 1 ? "" : "s"}`
                : data
                  ? "No follow-ups on this day"
                  : "Loading schedule…"}
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1">
              {(["All", "Day 4", "Day 8", "Day 14"] as const).map((chip) => (
                <Button
                  key={chip}
                  size="sm"
                  variant={touchFilter === chip && mailboxFilter === "All" ? "default" : "outline"}
                  onClick={() => {
                    setTouchFilter(chip);
                    setMailboxFilter("All");
                    setMailboxOpen(false);
                  }}
                >
                  {chip}
                </Button>
              ))}
              <Button
                size="sm"
                variant={mailboxFilter !== "All" ? "default" : "outline"}
                onClick={() => setMailboxOpen((open) => !open)}
              >
                Mailbox
              </Button>
            </div>
            <Button
              variant="outline"
              size="sm"
              disabled={!nextDueDay(groups, today, activeDate)}
              onClick={() => {
                const next = nextDueDay(groups, today, activeDate);
                if (next) selectDate(next);
              }}
            >
              Jump to next due day
            </Button>
          </div>
          {mailboxOpen ? (
            <div className="flex flex-wrap gap-1">
              {dayMailboxes.map((mailbox) => (
                <Button
                  key={mailbox}
                  size="sm"
                  variant={mailboxFilter === mailbox ? "default" : "outline"}
                  title={mailbox}
                  onClick={() => setMailboxFilter(mailbox)}
                >
                  {abbreviateMailbox(mailbox)}
                </Button>
              ))}
            </div>
          ) : null}
          <div className="max-h-[55vh] overflow-auto">
            <Table>
              <TableHeader>
                {table.getHeaderGroups().map((group) => (
                  <TableRow key={group.id}>
                    {group.headers.map((header) => (
                      <TableHead key={header.id}>
                        {header.isPlaceholder ? null : flexRender(header.column.columnDef.header, header.getContext())}
                      </TableHead>
                    ))}
                  </TableRow>
                ))}
              </TableHeader>
              <TableBody>
                {table.getRowModel().rows.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={columns.length} className="py-8 text-center text-muted-foreground">
                      {data ? "No follow-ups match this day or filter." : "Loading schedule…"}
                    </TableCell>
                  </TableRow>
                ) : (
                  table.getRowModel().rows.map((row) => (
                    <TableRow key={row.id} className="cursor-pointer" onClick={() => setActive(row.original)}>
                      {row.getVisibleCells().map((cell) => (
                        <TableCell key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</TableCell>
                      ))}
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          </div>
        </DialogContent>
      </Dialog>
      <ScheduleCopyDrawer lead={active} open={!!active} onOpenChange={(open) => !open && setActive(null)} />
    </div>
  );
}
