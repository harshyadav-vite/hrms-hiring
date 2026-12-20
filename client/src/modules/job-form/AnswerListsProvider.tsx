import { useMemo, type ReactNode } from "react";
import { api, cpath } from "@/api/client";
import {
  useAnswerListOptions,
  type AnswerListItems,
  type AnswerListRow,
  type QualificationRow,
} from "@/api/hooks/masterLists";
import type { ListResponse } from "@/shared/hooks/useListQuery";
import { BuilderListsContext, type BuilderLists } from "@/form-engine/builder/lists";
import { usePermission } from "@/shared/auth";

/** At most this many names are read: a question holds 100 options and an education question 100 suggestions. */
const PAGE = 100;

async function qualifications(company: string): Promise<QualificationRow[]> {
  const res = await api.get<ListResponse<QualificationRow>>(
    cpath(company, "/masters/qualifications"),
    {
      params: { status: "active", pageSize: String(PAGE), sort: "name" },
    },
  );
  return res.data.results;
}

function ListsLoaded({ company, children }: { company: string; children: ReactNode }) {
  const choices = useAnswerListOptions(company);
  const value = useMemo<BuilderLists>(
    () => ({
      answerLists: {
        loading: choices.isPending,
        failed: choices.isError,
        lists: (choices.data ?? []).map((l) => ({
          id: l.id,
          name: l.name,
          itemCount: l.itemCount,
        })),
      },
      // Fill and Refresh read the master data straight from the server (no cache) so a refresh is current.
      fetchItems: async (source) => {
        if (source.type === "qualifications") {
          const rows = await qualifications(company);
          return { name: source.name, items: rows.map((r) => ({ id: r.id, label: r.name })) };
        }
        const [row, items] = await Promise.all([
          api.get<AnswerListRow>(cpath(company, `/masters/answer-lists/${source.id}`)),
          api.get<AnswerListItems>(cpath(company, `/masters/answer-lists/${source.id}/items`)),
        ]);
        return {
          name: row.data.name,
          items: items.data.items.map((i) => ({ id: i.id, label: i.label })),
        };
      },
      fetchQualificationNames: async () => (await qualifications(company)).map((r) => r.name),
    }),
    [company, choices.isPending, choices.isError, choices.data],
  );
  return <BuilderListsContext.Provider value={value}>{children}</BuilderListsContext.Provider>;
}

/**
 * Gives the form builder access to the company's answer lists and qualifications ("Fill from a list",
 * "Suggest degrees"). Only for people who may read masters; for everyone else the builder simply does
 * not offer those buttons.
 */
export function AnswerListsProvider({
  company,
  children,
}: {
  company: string;
  children: ReactNode;
}) {
  const canView = usePermission("masters.view");
  return canView ? <ListsLoaded company={company}>{children}</ListsLoaded> : <>{children}</>;
}
