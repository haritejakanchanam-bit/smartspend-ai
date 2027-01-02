import React from "react";
import { X } from "lucide-react";

function Modal({
  title,
  onClose,
  children,
}) {
  return (
    <div
      className="modal-overlay"
      onMouseDown={(event) => {
        if (
          event.target === event.currentTarget
        ) {
          onClose();
        }
      }}
    >

      <div className="modal">

        <div className="modal-header">

          <h2>{title}</h2>

          <button
            className="modal-close"
            onClick={onClose}
            title="Close"
          >
            <X size={18} />
          </button>

        </div>

        {children}

      </div>

    </div>
  );
}

export default Modal;