import * as Radix from "@radix-ui/react-dialog";
import type { ComponentProps } from "react";

export const Dialog = Radix.Root;
export const DialogClose = Radix.Close;

export function DialogContent(props: ComponentProps<typeof Radix.Content>) {
  return (
    <Radix.Portal>
      <Radix.Overlay data-slot="dialog-overlay" className="overlay" />
      <Radix.Content data-slot="dialog-content" className="dialog" {...props} />
    </Radix.Portal>
  );
}

export function DialogTitle(props: ComponentProps<typeof Radix.Title>) {
  return <Radix.Title data-slot="dialog-title" {...props} />;
}

export function DialogDescription(
  props: ComponentProps<typeof Radix.Description>,
) {
  return <Radix.Description data-slot="dialog-description" {...props} />;
}
