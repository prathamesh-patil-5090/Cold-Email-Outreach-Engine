"use client";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { DedupeMatch } from "@/types/sheet";

export function DedupePreviewTable({ matches }: { matches: DedupeMatch[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Dedupe preview</CardTitle>
        <CardDescription>
          Matches against Client Leads status and the test spreadsheet by company, domain, or email.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Sheet</TableHead>
              <TableHead>Lead ID</TableHead>
              <TableHead>Company</TableHead>
              <TableHead>Email</TableHead>
              <TableHead>Match</TableHead>
              <TableHead>Status</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {matches.length === 0 ? (
              <TableRow>
                <TableCell colSpan={6} className="text-muted-foreground">
                  No company, domain, or email match on the test or live tracker.
                </TableCell>
              </TableRow>
            ) : (
              matches.map((match) => (
                <TableRow key={`${match.source}-${match.leadId}`}>
                  <TableCell>{match.source}</TableCell>
                  <TableCell>{match.leadId}</TableCell>
                  <TableCell className="max-w-40 truncate" title={match.company}>
                    {match.company}
                  </TableCell>
                  <TableCell className="max-w-40 truncate" title={match.email}>
                    {match.email}
                  </TableCell>
                  <TableCell>{match.reason}</TableCell>
                  <TableCell>
                    <Badge variant="outline">{match.status}</Badge>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}
