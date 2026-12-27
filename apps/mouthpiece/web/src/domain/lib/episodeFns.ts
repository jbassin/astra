/**
 * The server functions the route loaders call. Only `createServerFn` definitions live here
 * (akasha's `pageDataFns.ts` shape): the Start compiler strips each handler from the client
 * build, and with it the catalog and transcripts, so they never reach the browser bundle.
 */
import { createServerFn } from "@tanstack/react-start";
import { getRequest } from "@tanstack/react-start/server";

import { isLocalRequest } from "./clientNetwork";
import { catalogData, episodePageData } from "./episodeData";

// The dev server has no Traefik in front of it, so it shows everything.
const showsSpecials = () => import.meta.env.DEV || isLocalRequest(getRequest().headers);

export const getCatalog = createServerFn({ method: "GET" }).handler(() =>
  catalogData(showsSpecials()),
);

export const getEpisodePage = createServerFn({ method: "GET" })
  .validator((id: string) => id)
  .handler(({ data }) => episodePageData(data, showsSpecials()));
