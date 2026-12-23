export const requireOrganizationSlug = (slug: string | null) => {
  if (!slug) throw new Error('An organization slug is required for this route.')
  return slug
}

export const isDashboardOrganization = <T extends { slug: string | null }>(
  organization: T,
): organization is T & { slug: string } => !!organization.slug
